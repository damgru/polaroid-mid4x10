"""Generate a private QEMU boot sound and check Android primary stream setup."""
import argparse
import io
import math
from pathlib import Path
import re
import struct
import wave
import zipfile
import zlib

from check_stock import read_local, require


def tone():
    """Half a second of stereo PCM, distinct channels at about -24 dBFS."""
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
        frames = bytearray()
        for i in range(22050):
            gain = 2048 * min(1, i / 441, (22049 - i) / 441)
            for hz in (440, 660):
                frames.extend(struct.pack("<h", round(gain * math.sin(math.tau * hz * i / 44100))))
        wav.writeframes(frames)
    return out.getvalue()


def _png(width, height, image):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(image)) + chunk(b"IEND", b""))


def frame(offset):
    background = b"\x0f\x18\x29"
    line = b"\0" + background * 1024
    bar = b"\0" + background * offset + b"\x57\xdf\xd0" * 128 + background * (896 - offset)
    image = line * 292 + bar * 16 + line * 292
    return _png(1024, 600, image)


def low_rate_clip():
    """Silent 192x32 Android boot indicator with interruptible pauses."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(zipfile.ZipInfo("desc.txt"), b"192 32 10\np 0 29 pulse\n")
        for index in range(3):
            def pixel(x, y):
                for i, center in enumerate((48, 96, 144)):
                    if (x - center)**2 + (y - 16)**2 <= 9**2:
                        return b"\x57\xdf\xd0" if i == index else b"\x25\x4c\x59"
                return bytes(3)
            pixels = b"".join(b"\0" + b"".join(pixel(x, y) for x in range(192)) for y in range(32))
            archive.writestr(zipfile.ZipInfo(f"pulse/{index:03d}.png"), _png(192, 32, pixels))
    return out.getvalue()


def boot_clip(path):
    require(not path.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "keep boot animation outside the repository")
    with path.open("xb") as output, zipfile.ZipFile(output, "w") as archive:
        for name, data in (("desc.txt", b"1024 600 2\np 0 0 part0\n"),
                           ("part0/000.png", frame(368)), ("part0/001.png", frame(528)),
                           ("part0/audio.wav", tone())):
            archive.writestr(zipfile.ZipInfo(name), data)


def check_audio_boot(console, logcat, *, loopback=False):
    _check_streams(console, logcat, loopback=loopback)


def _check_streams(console, logcat, *, loopback):
    """Match the first primary stream setup; opening a stream does not transfer PCM."""
    console = console.replace(b"\r", b"")
    require(console.count(b"Kernel command line:") == 1, "expected one Android boot")
    if loopback:
        from image_boot import check_loopback
        check_loopback(console)
        require(b"Loading module /lib/modules/snd-aloop.ko with args 'index=0 pcm_substreams=1'" in console,
                "missing card 0 loopback options")
    require(not re.search(rb"avc:\s+denied.*(?:MessageQueue|/dev/snd/|u:r:(?:hal_audio_default|audioserver):)"
                          rb"|permissive=1|enforcing=0|selinux=permissive|Kernel panic", console),
            "audio denial, permissive mode or kernel panic")

    def service(name, domain):
        service = rb"service '" + re.escape(name) + rb"'"
        launches = list(re.finditer(rb"init: \.\.\. started " + service + rb" has pid ([1-9]\d*)\b", console))
        require(len(launches) == 1, "missing or repeated " + name.decode())
        pid = launches[0][1]
        require(not re.search(rb"init: (?:Service |Sending SIG\w+ to service )'" + re.escape(name)
                              + rb"' \(pid ", console), name.decode() + " stopped")
        require(b"servicemanager: Caller(pid=" + pid + b",uid=1041,sid=u:r:" + domain
                + b":s0) Found android.hardware.audio.core.IModule/default in device VINTF manifest."
                in console[launches[0].end():], "missing primary module lookup by " + name.decode())
        return pid

    hal = service(b"vendor.audio-hal-aidl", b"hal_audio_default")
    server = service(b"audioserver", b"audioserver")
    require(hal != server, "duplicate audio PID")
    records = re.findall(rb"(?m)^\S+ +\S+ +1041 +(\d+) +(\d+) +[A-Z] +([^\r\n]+)", logcat)
    require(not any(re.search(rb"FMQ mmap failed|command FMQ is invalid", line)
                    for pid, _, line in records if pid in (hal, server)), "audio transport failure")
    events = iter(records)

    def expect(pid, pattern):
        for source, tid, message in events:
            if source == pid and (match := re.fullmatch(pattern, message)):
                return tid, match
            if (source == server and re.match(rb"DeviceHalAidl: \[.*\] open(Input|Output)Stream:", message)
                    or source == hal and message == b"AHAL_Stream: close"):
                raise ValueError("unexpected stream transition before audio setup")
        raise ValueError("missing audio event " + pattern.decode())

    expect(hal, rb"AHAL_Module: setMasterVolume: default: 1")
    expect(hal, rb"AHAL_Module: setMasterMute: default: 0")
    expect(server, rb"AudioFlinger: openOutput\(\).* Device AUDIO_DEVICE_OUT_SPEAKER, .*"
                   rb"SamplingRate 44100, Format 0x000001, Channels 0x3, flags 0x2")
    threads = set()
    for direction, devices, route in ((b"Output", b"2", b"OUT_SPEAKER"), (b"Input", b"80000004", b"IN_MICROPHONE")):
        expect(server, rb"DeviceHalAidl: \[default\] open" + direction + rb"Stream: handle: \d+ devices "
               + devices + rb" flags \d+ mixPortHalId \d+")
        expect(hal, rb"AHAL_Module: open" + direction + rb"Stream: default: port config id \d+, .*buffer size 4096 frames")
        expect(hal, rb"AHAL_StreamPrimary: setConnectedDevices: \[AudioDevice\{type: AudioDeviceDescription\{type: "
               + route + rb", .*")
        if direction == b"Output":
            expect(server, rb"AudioFlinger: HAL output buffer size 4096 frames, normal sink buffer size 4096 frames")
        tid, match = expect(server, rb"AudioFlinger: AudioFlinger's thread \S+ tid=(\d+) ready to run")
        require(tid == match[1] and tid not in threads, "invalid or repeated AudioFlinger thread")
        threads.add(tid)
    return hal


def check_sequence(logcat, capture):
    """Use only the receiver main thread and independently count tagged blocks."""
    packets = re.findall(capture + rb"packet id=(\d+) frame=(\d+)\r?$", logcat, re.MULTILINE)
    entries = [(int(tag), int(frame)) for tag, frame in packets]
    require(entries and all(0 <= tag < 100 and frame > 0 for tag, frame in entries),
            "missing or invalid indexed audio packets")
    last = {}
    repeats = ring = jumps = spacing = 0
    for index, (tag, frame) in enumerate(entries):
        if tag in last:
            repeats += 1
            ring += frame - last[tag] == 4096
        last[tag] = frame
        if index:
            previous, start = entries[index - 1]
            require(frame > start, "non-increasing packet positions")
            jumps += tag != previous + 1
            spacing += frame - start != 441
    stats = (len(last), 100 - len(last), repeats, ring, jumps, spacing)
    summaries = re.findall(capture + rb"sequence unique=(\d+) missing=(\d+) repeats=(\d+) "
                           rb"ring4096=(\d+) jumps=(\d+) spacing=(\d+)\r?$", logcat, re.MULTILINE)
    require(len(summaries) == 1 and tuple(map(int, summaries[0])) == stats,
            "incomplete or inconsistent sequence summary")
    require(stats == (100, 0, 0, 0, 0, 0),
            "indexed audio: unique=%d missing=%d repeats=%d ring4096=%d jumps=%d spacing=%d" % stats)


def check_positions(trace, first, before, after):
    """Measure gaps in zero-based PCM_IN frames, independently of the stop clock."""
    def rows(kind, pattern):
        prefix = b"snd-aloop: VM " + kind + b" "
        found = re.findall(prefix + pattern + rb"\r?$", trace, re.MULTILINE)
        require(len(found) == trace.count(prefix), "malformed ALSA position record")
        return [tuple(map(int, row)) for row in found]

    runs = rows(b"RUN", rb"id=(\d+) first=(\d+) end=(\d+)")
    events = rows(b"XRUN", rb"valid=(\d+) silent=(\d+) frames id=(\d+) first=(\d+) mono=(\d+)")
    summary = rows(b"END", rb"frames=(\d+) runs=(\d+) xruns=(\d+) uncertain=(\d+)")
    require(len(summary) == 1, "need exactly one ALSA capture report")
    total, nruns, nxruns, uncertain = summary[0]
    require(not uncertain and 0 < nruns <= 64 and nruns == len(runs) and nxruns == len(events),
            "incomplete ALSA trace, suppressed warnings or ambiguous drain")
    require(trace.rfind(b"snd-aloop: VM ") == trace.rfind(b"snd-aloop: VM END "),
            "ALSA events after capture report")
    end = first + 44100
    require(0 <= first < end <= total and 0 < before <= after, "invalid signal or stop bounds")

    previous = -1
    covered = 0
    for index, (number, start, stop) in enumerate(runs, 1):
        require(index == number and previous < start < stop <= total, "invalid ALSA data runs")
        covered += max(0, min(stop, end) - max(start, first))
        previous = stop

    report = [f"PCM_IN signal [{first}, {end}), missing={44100 - covered}, XRUNs={nxruns}"]
    previous_end = previous_time = 0
    for index, (valid, silent, number, start, mono) in enumerate(events, 1):
        stop = start + silent
        require(index == number and previous_end <= start < stop <= total and mono > previous_time,
                "invalid ALSA underrun order")
        require(not any(a < stop and start < b for _, a, b in runs), "XRUN overlaps copied data")
        require(not valid or any(a <= start - valid and b == start for _, a, b in runs),
                "missing data immediately before XRUN")
        phase = "before" if stop <= first else "after" if start >= end else "inside"
        observed = "before" if mono < before else "after" if mono > after else "during"
        report.append(f"XRUN {index} [{start}, {stop}), offset={start - first:+d} frames, "
                      f"{phase} signal, observed {observed} requestStop")
        previous_end, previous_time = stop, mono
    require(covered == 44100, "\n".join(report))
    return "\n".join(report)


def check_stereo(console, logcat, *, reject_drops=False, sustained=False, indexed=False,
                 reject_xruns=False, positions=False):
    """Match independent AudioTrack and ALSA probes on the same loopback boot."""
    hal = _check_streams(console, logcat, loopback=True)
    pids = set()
    starts_at = {}
    exits = {}

    tag = b" I MID4X10Audio: "

    def service(name, uid):
        service = b"'mid4x10-audio-" + name + b"'"
        starts = re.findall(rb"init: \.\.\. started service " + service + rb" has pid ([1-9]\d*)\b", console)
        require(len(starts) == 1 and starts[0] not in pids, "missing or repeated audio probe")
        pid = starts[0]
        pids.add(pid)
        starts_at[name] = console.index(b"init: ... started service " + service + b" has pid ")
        exits[name] = console.find(b"init: Service " + service + b" (pid " + pid + b") exited with status 0 ")
        require(exits[name] >= 0, "audio probe did not exit successfully")
        return rb"^\S+ +\S+ +" + uid + b" +" + pid + b" +" + pid + tag

    gate = service(b"wait", b"shell")
    capture = service(b"test", b"1003")
    player = service(b"play", b"shell")
    if reject_xruns or positions:
        indexed = True
        begin = min(starts_at[b"test"], starts_at[b"play"])
        require(max(starts_at[b"test"], starts_at[b"play"]) < exits[b"play"] < exits[b"test"],
                "missing overlapping player and receiver lifetimes")
        trace = console[begin:exits[b"test"]]
        if reject_xruns:
            require(b"snd-aloop: VM XRUN" not in trace, "virtual ALSA reported an XRUN during the probe")
    offset = 0

    def event(prefix, message):
        nonlocal offset
        match = re.compile(prefix + message + rb"\r?$", re.MULTILINE).search(logcat, offset)
        require(match, "missing or misordered stereo probe event: " + message.decode())
        offset = match.end()
        return match

    event(gate, b"gate ready, handing off to ALSA verifier")
    event(capture, b"ALSA 0,1 ready")
    event(player, b"AAudio open AAUDIO_OK")
    opened = offset
    event(player, b"writing AudioTrack 44100 Hz stereo")
    start = offset
    event(player, b"AudioTrack frames=44100")
    written = offset
    # Older captures closed after the first five blocks. Keep those usable
    # for signal detection but require the extended receiver for duration.
    if indexed:
        sustained = reject_drops = True
    if sustained:
        require(exits[b"play"] < exits[b"test"], "receiver exited before player")
        summary = event(capture, rb"capture matched=(\d+) span=(\d+) tail=1000")
        if indexed:
            check_sequence(logcat[start:summary.start()], capture)
        matched, span = map(int, summary.groups())
    else:
        offset = start
    result = event(capture, rb"PASS ALSA 0,1 stereo 1100/1700 Hz consecutive=(\d+) gaps=(\d+)")
    best, gaps = map(int, result.groups())
    require(best >= 5, "short stereo signal")
    if sustained:
        require(matched <= 100, f"detected {matched} matching blocks for 100 sent")
        require(gaps == 0 and 20 <= best <= matched and 80 <= matched <= span <= 200,
                "need 800 ms of stereo within two seconds, 200 ms continuous and no capture gaps")
    if reject_drops:
        # Legacy readers may exit before the last HAL write. Include the
        # player's close when available, preserving older filtered logs.
        close = re.compile(player.removesuffix(b"I MID4X10Audio: ")
                           + rb"[ID] AAudio *: AAudioStream_close\(s#\d+\) returned 0 -+\r?$",
                           re.MULTILINE).search(logcat, written)
        interval = logcat[opened:max(close.end() if close else written, offset)]
        loss = (rb"(?m)^\S+ +\S+ +1041 +" + hal + rb" +\d+ +[A-Z] +AHAL_.*"
                rb"(?:skipping transfer|incomplete data sent, dropping|Error writing into ALSA"
                rb"|Error while reading from the pipe|Error writing into the pipe)")
        require(not re.search(loss, interval), "audio HAL reported skipped or dropped frames")
    if positions:
        packets = logcat[start:summary.start()]
        first = re.findall(capture + rb"packet id=0 frame=(\d+)\r?$", packets, re.MULTILINE)
        stops = re.findall(player + rb"stop before=(\d+) after=(\d+)\r?$",
                           logcat[written:summary.start()], re.MULTILINE)
        require(len(first) == len(stops) == 1, "need one indexed start and one timed player stop")
        return check_positions(trace, int(first[0]) - 1, *map(int, stops[0]))


def _check_record_boot(console, logcat):
    """Correlate the broadcast with system_server and exclude simultaneous WebView tests."""
    from check_launch import STAMP, fork

    server, events = fork(console, logcat)
    require(not re.search(rb"MidWebProbe *:|am_proc_start: +\[0,\d+,\d+,org\.mid4x10\.webprobe[,\]]",
                          logcat), "WebView experiment in same boot")

    def one(pattern, label):
        hits = list(re.finditer(STAMP + pattern + rb"\r?$", events, re.MULTILINE))
        require(len(hits) == 1, "expected one " + label)
        return hits[0].start()

    system = rb"1000 +" + server + rb" +\d+ I UserController: "
    shell = rb"shell +\d+ +\d+ I "
    posted = one(system + rb"Posting BOOT_COMPLETED user #0", "boot broadcast")
    complete = one(system + rb"Finished processing BOOT_COMPLETED for u0", "boot completion")
    history = one(shell + rb"MidRecordBoot *: u0-broadcast-finished", "broadcast history marker")
    idle = one(shell + rb"MidRecordBoot *: cpu-idle-ready", "CPU idle marker")
    gate = one(shell + rb"MID4X10Record: gate ready", "audio gate")
    # History may precede the asynchronous completion callback. Both must precede idle.
    require(posted < complete < idle < gate and posted < history < idle,
            "capture not gated on full broadcast completion")


def check_record(console, logcat, *, synchronized=False, after_boot=False):
    """Check the reverse cable, device 1 playback into the primary input on device 0."""
    if after_boot:
        _check_record_boot(console, logcat)
        synchronized = True
    hal = _check_streams(console, logcat, loopback=True)
    require(b"Machine model: linux,dummy-virt" in console, "expected the isolated QEMU virt guest")
    pids = {hal}
    services = []

    def service(name, uid):
        label = b"'mid4x10-audio-" + name + b"'"
        launches = list(re.finditer(rb"init: \.\.\. started service " + label + rb" has pid ([1-9]\d*)\b", console))
        require(len(launches) == 1 and launches[0][1] not in pids, "missing or repeated input probe")
        pid = launches[0][1]
        pids.add(pid)
        services.append((label, pid, launches[0].end()))
        return rb"^\S+ +\S+ +" + uid + b" +" + pid + b" +" + pid + rb" I MID4X10Record: "

    gate = service(b"wait", b"shell")
    source = service(b"test", b"1003")
    recorder = service(b"play", b"shell")

    def event(prefix, pattern):
        entries = list(re.finditer(prefix + pattern + rb"\r?$", logcat, re.MULTILINE))
        require(len(entries) == 1, "missing or repeated input event " + pattern.decode())
        return entries[0]

    ready = event(gate, b"gate ready")
    armed = event(source, b"Loopback input stimulus armed")
    opened = event(recorder, rb"AAudio input open (\S+)")
    require(opened[1] == b"AAUDIO_OK", "input open failed, check record permissions and policy")
    started = event(recorder, rb"AudioRecord start (\S+)")
    require(started[1] == b"AAUDIO_OK", "AudioRecord start denied or failed")
    first = event(recorder, b"first input block via AudioRecord")
    write = event(source, b"ALSA 0,1 PCM_OUT rc=0 frames=88200 errno=0")
    stats = event(recorder, rb"blocks=(\d+) zero=(\d+) short=(\d+) tones=(\d+) unique=(\d+) "
                            rb"repeated=(\d+) jumps=(\d+) spacing=(\d+) best=(\d+) xruns=(-?\d+)")
    require(ready.end() < armed.start() < write.start() < stats.start()
            and ready.end() < opened.start() < started.start() < first.start() < write.start(),
            "input probe order mismatch or no lead-in")
    if synchronized:
        trigger = event(source, b"input ready, starting stimulus")
        drained = event(source, b"ALSA 0,1 PCM_OUT drained")
        require(max(first.end(), armed.end()) < trigger.start() < write.start()
                and write.end() < drained.start() < stats.start(), "invalid stimulus handshake")
    require(re.search(rb"(?m)^\S+ +\S+ +1041 +" + hal
                      + rb" +\d+ D alsa_device_proxy: proxy_open\(card:0 device:0 PCM_IN\)\r?$",
                      logcat[ready.end():write.start()]), "missing primary ALSA input open before stimulus")
    blocks, zero, short, tones, unique, repeats, jumps, spacing, best, xruns = map(int, stats.groups())
    require(zero < blocks, "AudioRecord returned only zeros, check microphone mute and routing")
    # Reads may start at any phase of a 441-frame block. Only the two edge
    # windows can straddle the silent padding around the 100 encoded blocks.
    require(blocks == 3300 and zero <= blocks - 100 and short <= blocks * 440 and 99 <= tones <= 101
            and (unique, repeats, jumps, spacing, best, xruns) == (100, 0, 0, 0, 100, 0),
            f"incomplete input, tones={tones} unique={unique} repeated={repeats} best={best} xruns={xruns}")
    require(stats.end() < event(recorder, b"PASS AudioRecord indexed input").start(), "premature input result")
    exits = []
    for label, pid, start in services:
        exit_ok = b"init: Service " + label + b" (pid " + pid + b") exited with status 0 "
        require(console.count(exit_ok, start) == 1, "missing clean input probe exit")
        exits.append(console.index(exit_ok, start))
    require(exits[0] < services[1][2] < services[2][2] < exits[1] < exits[2],
            "expected the recorder to overlap and outlast the stimulus")


def check_clip_request(console, logcat):
    """OpenSL setup may be skipped even after BootAnimation logs a play request."""
    starts = re.findall(rb"init: \.\.\. started service 'bootanim' has pid ([1-9]\d*)\b", console)
    require(len(starts) == 1, "expected one boot animation")
    prefix = rb"(?m)^\S+ +\S+ +1003 +" + starts[0] + rb" +\d+ +([A-Z]) audioplay *: ([^\r\n]+)"
    messages = re.findall(prefix, logcat)
    require(not any(level in (b"E", b"F") or b"Audio service is not ready yet" in message
                    for level, message in messages), "boot sound skipped or player failed")
    sequence = iter(message for _, message in messages)
    require(b"found audio.wav, creating playback engine" in sequence, "missing boot sound setup")
    require(b"playing clip for part0, size=88244" in sequence, "missing boot sound request")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    clip = modes.add_parser("clip", help="generate an uncompressed bootanimation.zip outside the repository")
    clip.add_argument("output", type=Path)
    check = modes.add_parser("check", help="check the primary HAL and AudioFlinger startup")
    check.add_argument("console", type=Path)
    check.add_argument("logcat", type=Path)
    check.add_argument("--loopback", action="store_true", help="also require ALSA loopback in first-stage init")
    check.add_argument("--clip-request", action="store_true", help="require an audioplay request without player errors")
    stereo = modes.add_parser("stereo", help="require the shell AudioTrack probe and independent ALSA capture")
    stereo.add_argument("--reject-drops", action="store_true",
                        help="fail on logged HAL transfer loss during the probe")
    stereo.add_argument("--sustained", action="store_true", help="require extended capture and 800 ms of tone")
    stereo.add_argument("--indexed", action="store_true",
                        help="require 100 sequential blocks, sustained tones and no reported drops")
    stereo.add_argument("--reject-xruns", action="store_true",
                        help="also require indexed playback and reject logged VM loopback underruns")
    stereo.add_argument("--positions", action="store_true",
                        help="require indexed audio and full PCM_IN coverage, report XRUN offsets")
    stereo.add_argument("console", type=Path)
    stereo.add_argument("logs", nargs="+", type=Path, help="logcat files from one guest, oldest first")
    record = modes.add_parser("record", help="check the separate indexed AudioRecord input experiment")
    record.add_argument("--synchronized", action="store_true",
                        help="also require stimulus after the first read and a successful ALSA drain")
    record.add_argument("--after-boot", action="store_true",
                        help="require synchronized capture after user 0 boot completion and CPU idle, without WebView")
    record.add_argument("console", type=Path)
    record.add_argument("logs", nargs="+", type=Path, help="logcat files from one guest, oldest first")
    args = parser.parse_args()
    if args.action == "clip":
        boot_clip(args.output)
    elif args.action == "record":
        check_record(read_local(args.console, 64 << 20), b"\n".join(read_local(p, 8 << 20) for p in args.logs),
                     synchronized=args.synchronized, after_boot=args.after_boot)
        print("Virtual AudioRecord input verified. Physical microphone untested.")
    elif args.action == "stereo":
        console = read_local(args.console, 64 << 20)
        logcat = b"\n".join(read_local(p, 8 << 20) for p in args.logs)
        report = check_stereo(console, logcat, reject_drops=args.reject_drops, sustained=args.sustained,
                              indexed=args.indexed, reject_xruns=args.reject_xruns, positions=args.positions)
        if report:
            print(report)
        print("Stereo signal verified on the virtual ALSA card. Physical playback untested.")
    else:
        console = read_local(args.console, 64 << 20)
        logcat = read_local(args.logcat, 64 << 20)
        check_audio_boot(console, logcat, loopback=args.loopback)
        if args.clip_request:
            check_clip_request(console, logcat)
            print("Boot sound requested by BootAnimation.")
        print("Primary speaker and microphone setup observed. PCM transfer and physical I/O remain unverified.")
