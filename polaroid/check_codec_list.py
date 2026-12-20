#!/usr/bin/env python3
"""Verify initial software Codec2 discovery, independently of frame decoding."""
import argparse
from pathlib import Path
import re

from check_launch import PID, STAMP
from check_stock import read_local, require


TYPES = (b"avc", b"hevc", b"av01", b"x-vnd.on2.vp8", b"x-vnd.on2.vp9")
SERVICE = rb"'media\.codeclist\.generator'"


def inventory(console, log):
    require(console.count(b"Kernel command line:") == 1 and b"Kernel panic" not in console,
            "expected one guest boot")
    launch = re.search(rb"init: \.\.\. started service " + SERVICE + rb" has pid (" + PID + rb")\r?$",
                       console, re.M)
    require(launch, "missing media codec list generator")
    pid = launch[1]
    end = re.search(rb"init: Service " + SERVICE + rb" \(pid " + pid + rb"\) ([^\r\n]+)",
                    console[launch.end():])
    require(end and end[1].startswith(b"exited with status 0 "), "generator did not exit cleanly")
    lookup = (b"servicemanager: Caller(pid=" + pid + b",uid=1013,sid=u:r:mediacodeclist_generator:s0) "
              b"Found android.hardware.media.c2.IComponentStore/software in framework VINTF manifest.")
    require(lookup in console[launch.end():launch.end() + end.start()], "missing AIDL software lookup")

    prefix = STAMP + rb"media +" + pid + rb" +"
    launch = re.search(prefix + rb"(" + PID + rb") I MediaCodecListGenerator: Generating MediaCodecList\.\.\.\r?$",
                       log, re.M)
    require(launch, "missing generator thread")
    owner = prefix + launch[1] + rb" I "
    finish = re.compile(owner + rb"MediaCodecListGenerator: MediaCodecList generated and serialized "
                        rb"\(([1-9]\d*) bytes\)\.\r?$", re.M).search(log, launch.end())
    require(finish, "missing serialized list")
    body = log[launch.end():finish.start()]
    services = re.search(owner + rb'Codec2Client: Available Codec2 services: "software" "__ApexCodecs__"\r?$',
                         body, re.M)
    require(services and b"Generating MediaCodecList..." not in body, "unexpected services or repeated generation")
    formats = set(re.findall(owner + rb"Codec2InfoBuilder: adding type 'video/([^'\r\n]+)'\r?$",
                             body[services.end():], re.M))
    require(set(TYPES) <= formats, "missing expected video formats")
    return int(finish[1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logs", nargs="+", type=Path, help="uid/threadtime logcat, oldest first")
    args = parser.parse_args()
    try:
        size = inventory(read_local(args.console, 64 << 20),
                         b"\n".join(read_local(p, 8 << 20) for p in args.logs))
    except (OSError, ValueError):
        parser.error("Incomplete software codec list evidence")
    print(f"AVC, HEVC, AV1, VP8 and VP9 advertised. Serialized list: {size} bytes. Decode unverified.")
