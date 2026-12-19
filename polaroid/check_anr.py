#!/usr/bin/env python3
"""Identify a SystemUI startup ANR waiting for SurfaceFlinger's RenderEngine on ARM.

Use a single private /data/anr trace. Optional --mesa requires a matching ARM
ELF with symbols. Reports only fixed labels, never raw traces or tool errors.
A sample in the texture sampler does not establish why RenderEngine was busy.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys


class Missing(Exception):
    """Fixed diagnostic label only."""


def one(pattern, text, label):
    matches = re.findall(pattern, text, re.MULTILINE)
    if len(matches) != 1:
        raise Missing(label)
    return matches[0]


def process(trace, name):
    marker = r"^----- pid (\d+) at [^\n]+ -----\nCmd line: " + re.escape(name) + r"$"
    pid = one(marker, trace, "process")
    before, body = re.split(marker.replace(r"(\d+)", pid), trace, flags=re.MULTILINE)
    body = body.split("\n----- ", 1)
    if len(body) != 2 or not body[1].startswith("end " + pid + " -----"):
        raise Missing("truncated process")
    if not re.search(r"^ABI: 'arm'$", body[0], re.MULTILINE):
        raise Missing("ARM32 ABI")
    binder = before.rsplit("\nproc ", 1)[-1]
    if not binder.startswith(pid + "\ncontext binder\n") or "\n----- " in binder:
        raise Missing("binder process")
    return pid, binder.split("\ncontext ", 2)[1], body[0]


def thread(body, name):
    return one(r'^"' + name + r'" ([^\n]*(?:\n[ \t]+[^\n]+)*)', body, "thread")


def stack(body, *frames):
    lines = iter(body.splitlines())
    for frame in frames:
        if not any(re.match(r"\s+(?:native: )?(?:#\d+ pc [0-9a-f]+ +|at )", line)
                   and frame in line for line in lines):
            raise Missing("stack")


def transaction(binder, direction, tid, src, dst):
    block = one(r"^  thread " + tid + r": [^\n]*\n((?:    [^\n]+\n?)+)", binder, "binder thread")
    return one(r"^    " + direction + r" transaction (\d+): [0-9a-f]+ from "
               + src + ":" + src + " to " + dst
               + r":(\d+) code ([0-9a-f]+) flags ([0-9a-f]+) [^\n]* elapsed (\d+)ms\b",
               block, "binder transaction")


def evidence(trace):
    if trace.count("Subject: ") != 1 or not trace.startswith("Subject: "):
        raise Missing("single ANR")
    ui_pid, outgoing, ui = process(trace, "com.android.systemui")
    if one(r"^Subject: Process ProcessRecord\{[0-9a-f]+ (\d+):com\.android\.systemui/"
           r"[^}]+\} failed to complete startup$", trace, "startup ANR") != ui_pid:
        raise Missing("startup PID")
    main = thread(ui, "main")
    if one(r"\bsysTid=(\d+)\b", main, "main TID") != ui_pid:
        raise Missing("main TID")
    stack(main, "IPCThreadState::transact", "BpSurfaceComposer::getGpuContextPriority",
          "android.view.SurfaceControl.getGPUContextPriority(",
          "com.android.systemui.application.impl.SystemUIApplicationImpl.onCreate(")
    sid, incoming, sf = process(trace, "/system/bin/surfaceflinger")
    sent = transaction(outgoing, "outgoing", ui_pid, ui_pid, sid)
    tid = sent[1]
    received = transaction(incoming, "incoming", tid, ui_pid, sid)
    if (sent[:-1] != received[:-1] or int(sent[3], 16) & 1
            or int(received[-1]) < int(sent[-1])):
        raise Missing("synchronous binder pairing")
    receiver = one(r'^"binder:' + sid + r'_[0-9a-fA-F]+" sysTid=' + tid
                   + r'((?:\n[ \t]+[^\n]+)*)', sf, "SurfaceFlinger receiver")
    stack(receiver, "pthread_cond_wait", "RenderEngineThreaded::getContextPriority(",
          "SurfaceComposerAIDL::getGpuContextPriority(", "BnSurfaceComposer::onTransact(")
    return one(r"^\s*#00 pc ([0-9a-f]{8}) +/(?:system/)?vendor/lib/libgallium_dri\.so "
               r"(?:\([^\n]*\) )?\(BuildId: ([0-9a-f]{40})\)$",
               thread(sf, "RenderEngine"), "RenderEngine Gallium sample")


def tool(*command):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, timeout=30,
                          env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C",
                               "DEBUGINFOD_URLS": ""}).stdout


def symbolize(mesa, pc, build_id):
    mesa = mesa.resolve()
    headers = tool("readelf", "-hn", mesa)
    if not (re.search(r"Machine:\s+ARM\b", headers) and "ELF32" in headers
            and one(r"Build ID: ([0-9a-f]+)", headers, "ELF ID") == build_id):
        raise Missing("Mesa ARM ELF or Build ID mismatch")
    lines = tool("addr2line", "-fe", mesa, "0x" + pc).splitlines()
    known = {
        "get_texel_2d_no_border": "drivers/softpipe/sp_tex_sample.c",
        "exec_vector_binary": "auxiliary/tgsi/tgsi_exec.c",
    }
    for name, source in known.items():
        if (len(lines) == 2 and lines[0] == name
                and re.search(r"/gallium/" + re.escape(source) + r":[1-9]\d*\b", lines[1])):
            return name
    raise Missing("unrecognized Gallium sample")


class PrivateParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See --help.\n")


def main(argv=None):
    parser = PrivateParser(description=__doc__)
    parser.add_argument("anr", type=Path)
    parser.add_argument("--mesa", type=Path)
    args = parser.parse_args(argv)
    try:
        with args.anr.open("rb") as stream:
            raw = stream.read(32 * 1024 * 1024 + 1)
        if len(raw) > 32 * 1024 * 1024:
            raise Missing("trace too large")
        pc, build_id = evidence(raw.decode(errors="replace").replace("\r\n", "\n"))
        symbol = symbolize(args.mesa, pc, build_id) if args.mesa else None
    except Missing as error:
        print(f"INCONCLUSIVE: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError):
        print("INCONCLUSIVE: input or symbolizer error", file=sys.stderr)
        return 2
    print("MATCH: SystemUI startup ANR -> synchronous Binder getGpuContextPriority"
          " -> SurfaceFlinger waiting on RenderEngine -> Gallium")
    print("Mesa symbol: " + (symbol + " verified" if symbol else "not checked"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
