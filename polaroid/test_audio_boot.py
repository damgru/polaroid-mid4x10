"""Verify boot audio fixtures and distinguish routing from PCM playback."""
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
import wave
import zipfile

from check_audio_boot import boot_clip, check_audio_boot, check_clip_request, check_record, check_stereo, low_rate_clip


CONSOLE = b"""Kernel command line: test
init: Loaded kernel module /lib/modules/snd-timer.ko
init: Loading module /lib/modules/snd-aloop.ko with args 'index=0 pcm_substreams=1'
init: Loaded kernel module /lib/modules/snd-aloop.ko
init: Switching root
init: ... started service 'vendor.audio-hal-aidl' has pid 111
init: ... started service 'audioserver' has pid 222
servicemanager: Caller(pid=111,uid=1041,sid=u:r:hal_audio_default:s0) Found android.hardware.audio.core.IModule/default in device VINTF manifest.
servicemanager: Caller(pid=222,uid=1041,sid=u:r:audioserver:s0) Found android.hardware.audio.core.IModule/default in device VINTF manifest.
"""
LOG = b"""12-19 10:00:00 1041 111 111 D AHAL_Module: setMasterVolume: default: 1
12-19 10:00:01 1041 111 111 D AHAL_Module: setMasterMute: default: 0
12-19 10:00:02 1041 222 222 I AudioFlinger: openOutput() test Device AUDIO_DEVICE_OUT_SPEAKER, @:, SamplingRate 44100, Format 0x000001, Channels 0x3, flags 0x2
12-19 10:00:03 1041 222 222 D DeviceHalAidl: [default] openOutputStream: handle: 13 devices 2 flags 2 mixPortHalId 5
12-19 10:00:04 1041 111 111 D AHAL_Module: openOutputStream: default: port config id 8, has offload info? 0, buffer size 4096 frames
12-19 10:00:05 1041 111 111 D AHAL_StreamPrimary: setConnectedDevices: [AudioDevice{type: AudioDeviceDescription{type: OUT_SPEAKER, connection: }}]
12-19 10:00:06 1041 222 222 I AudioFlinger: HAL output buffer size 4096 frames, normal sink buffer size 4096 frames
12-19 10:00:07 1041 222 333 I AudioFlinger: AudioFlinger's thread 0xaa tid=333 ready to run
12-19 10:00:08 1041 222 222 D DeviceHalAidl: [default] openInputStream: handle: 14 devices 80000004 flags 0 mixPortHalId 6
12-19 10:00:09 1041 111 111 D AHAL_Module: openInputStream: default: port config id 10, buffer size 4096 frames
12-19 10:00:10 1041 111 111 D AHAL_StreamPrimary: setConnectedDevices: [AudioDevice{type: AudioDeviceDescription{type: IN_MICROPHONE, connection: }}]
12-19 10:00:11 1041 222 444 I AudioFlinger: AudioFlinger's thread 0xbb tid=444 ready to run
"""


class AudioBootTest(unittest.TestCase):
    def run_retry_test(self, name, start_marker, end_marker):
        root = Path(__file__).resolve().parent
        patch = (root / f"android/mid4x10-audio-{name}.patch").read_text()
        additions = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))
        start = additions.index(start_marker)
        end = additions.index(end_marker, start) + len(end_marker)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "helper.cc").write_text(additions[start:end] + "\n")
            if name == "input":
                # Compile the actual worker loop, including unchanged context.
                body = "\n".join(line[1:] for line in patch.splitlines() if line.startswith((" ", "+")))
                first = body.index("size_t bufferFramesWritten = 0;")
                last = body.index("\n        } else {", first)
                (Path(tmp) / "writer.inc").write_text(body[first:last] + "\n")
            binary = Path(tmp) / "test"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", tmp,
                            root / f"ram/audio_loopback/{name}_test.cpp", "-o", binary], check=True)
            subprocess.run([binary], check=True, timeout=10)

    def test_input_retry(self):
        self.run_retry_test("input", "template <class Source,", "\n}")

    def test_sink_retry(self):
        self.run_retry_test("sink", "namespace {", "}  // namespace")

    def test_pcm_retry(self):
        self.run_retry_test("pcm", "template <class Write>", "\n}")

    def test_stereo_requires_both_processes_and_distinct_signal(self):
        console = CONSOLE
        for pid, role in enumerate(("wait", "test", "play"), 444):
            console += (f"init: ... started service 'mid4x10-audio-{role}' has pid {pid}\n"
                        f"init: Service 'mid4x10-audio-{role}' (pid {pid}) exited with status 0 oneshot\n").encode()
        log = LOG + b"""
12-19 10:02:00 shell 444 444 I MID4X10Audio: gate ready, handing off to ALSA verifier
12-19 10:02:01 1003 445 445 I MID4X10Audio: ALSA 0,1 ready
12-19 10:02:11 shell 446 446 I MID4X10Audio: AAudio open AAUDIO_OK
12-19 10:02:12 shell 446 446 I MID4X10Audio: writing AudioTrack 44100 Hz stereo
12-19 10:02:13 1003 445 445 I MID4X10Audio: PASS ALSA 0,1 stereo 1100/1700 Hz consecutive=5 gaps=2
12-19 10:02:14 shell 446 446 I MID4X10Audio: AudioTrack frames=44100
"""
        check_stereo(console, log)
        check_stereo(console, log, reject_drops=True)
        for msg in (b"StreamPrimary: transfer: skipping transfer (4096 frames)",
                    b"StreamAlsaMonoPipe: Error writing into ALSA",
                    b"StreamAlsaMonoPipe: Error while reading from the pipe",
                    b"StreamAlsaMonoPipe: Error writing into the pipe",
                    b"StreamAlsaMonoPipe: transfer: sink 0 incomplete data sent, dropping 42"):
            warning = b"12-19 10:02:13 1041 111 777 W AHAL_" + msg + b"\n"
            noisy = log.replace(b"12-19 10:02:14", warning + b"12-19 10:02:14")
            check_stereo(console, noisy)
            with self.assertRaisesRegex(ValueError, "dropped frames"):
                check_stereo(console, noisy, reject_drops=True)
            check_stereo(console, noisy.replace(warning, warning.replace(b"111", b"888")), reject_drops=True)
            check_stereo(console, warning + log + warning, reject_drops=True)
            close = b"12-19 10:02:18 shell 446 446 D AAudio  : AAudioStream_close(s#1) returned 0 ---\n"
            with self.assertRaisesRegex(ValueError, "dropped frames"):
                check_stereo(console, log + warning + close, reject_drops=True)
            check_stereo(console, log + close + warning, reject_drops=True)
        for before, after in ((b"445 445 I MID4X10Audio: PASS", b"446 446 I MID4X10Audio: PASS"),
                              (b"1100/1700", b"440/660"), (b"frames=44100", b"frames=4410"),
                              (b"consecutive=5", b"consecutive=4"), (b"shell", b"root")):
            with self.assertRaises(ValueError):
                check_stereo(console, log.replace(before, after))
        with self.assertRaises(ValueError):
            check_stereo(console.replace(b"status 0", b"status 1"), log)

    def check_position_reports(self, console, indexed):
        player = b"12-19 10:02:18 shell 446 446 I MID4X10Audio: stop before=300 after=350\n"
        marker = b"12-19 10:02:24"
        timed = indexed.replace(marker, player + marker, 1)
        exit_test = b"init: Service 'mid4x10-audio-test'"
        run = b"snd-aloop: VM RUN id=1 first=60000 end=104100\r\n"
        end = b"snd-aloop: VM END frames=550000 runs=1 xruns=0 uncertain=0\r\n"

        def verify(trace, log=timed, **options):
            guest = console.replace(exit_test, trace + exit_test)
            return check_stereo(guest, log, positions=True, **options)

        self.assertIn("missing=0, XRUNs=0", verify(run + end, reject_xruns=True))
        for bad in (b"", run, end, end + run, run + end + end, run + run + end,
                    run + end.replace(b"uncertain=0", b"uncertain=1"),
                    run + end.replace(b"xruns=0", b"xruns=1"),
                    run + end.replace(b"runs=1", b"runs=65")):
            with self.assertRaises(ValueError):
                verify(bad, reject_xruns=True)
        for bad in (indexed, timed.replace(b"446 446 I MID4X10Audio: stop", b"446 447 I MID4X10Audio: stop"),
                    timed.replace(b"before=300", b"before=400"), timed.replace(player, player + player)):
            with self.assertRaises(ValueError):
                verify(run + end, bad)
        # One missing frame at either end must fail even without a logged XRUN.
        for bad in (run.replace(b"60000", b"60001"), run.replace(b"104100", b"104099")):
            with self.assertRaisesRegex(ValueError, "missing=1"):
                verify(bad + end)
        pre = b"snd-aloop: VM XRUN valid=0 silent=10 frames id=1 first=59990 mono=100\n"
        post = b"snd-aloop: VM XRUN valid=20 silent=5 frames id=2 first=104100 mono=360\n"
        trace = pre + post + run + end.replace(b"xruns=0", b"xruns=2")
        report = verify(trace)
        self.assertIn("offset=-10 frames, before signal, observed before requestStop", report)
        self.assertIn("offset=+44100 frames, after signal, observed after requestStop", report)
        with self.assertRaisesRegex(ValueError, "XRUN"):
            verify(trace, reject_xruns=True)
        for bad in (trace.replace(pre, b""), trace.replace(b"mono=360", b"mono=100"),
                    trace.replace(b"id=2", b"id=3"), trace.replace(b"silent=10", b"silent=11"),
                    trace.replace(b"valid=20", b"valid=50000")):
            with self.assertRaises(ValueError):
                verify(bad)

    def test_sustained(self):
        console = CONSOLE
        for pid, role in ((444, "wait"), (445, "test"), (446, "play")):
            console += f"init: ... started service 'mid4x10-audio-{role}' has pid {pid}\n".encode()
        for pid, role in ((444, "wait"), (446, "play"), (445, "test")):
            console += f"init: Service 'mid4x10-audio-{role}' (pid {pid}) exited with status 0 oneshot\n".encode()
        log = LOG + b"""
12-19 10:02:00 shell 444 444 I MID4X10Audio: gate ready, handing off to ALSA verifier
12-19 10:02:01 1003 445 445 I MID4X10Audio: ALSA 0,1 ready
12-19 10:02:11 shell 446 446 I MID4X10Audio: AAudio open AAUDIO_OK
12-19 10:02:12 shell 446 446 I MID4X10Audio: writing AudioTrack 44100 Hz stereo
12-19 10:02:14 shell 446 446 I MID4X10Audio: AudioTrack frames=44100
12-19 10:02:24 1003 445 445 I MID4X10Audio: capture matched=80 span=110 tail=1000
12-19 10:02:24 1003 445 445 I MID4X10Audio: PASS ALSA 0,1 stereo 1100/1700 Hz consecutive=20 gaps=0
"""
        check_stereo(console, log, sustained=True, reject_drops=True)
        receiver = b"12-19 10:02:24 1003 445 445 I MID4X10Audio: "
        packets = [receiver + b"packet id=%d frame=%d\n" % (i, 60001 + i * 441) for i in range(100)]
        stats = receiver + b"sequence unique=100 missing=0 repeats=0 ring4096=0 jumps=0 spacing=0\n"
        marker = receiver + b"capture matched="
        indexed = log.replace(marker, b"".join(packets) + stats + marker)
        check_stereo(console, indexed, indexed=True)
        self.check_position_reports(console, indexed)
        underrun = b"[  562.2] snd-aloop: VM XRUN valid=568 silent=314 frames\r\n"
        check_stereo(underrun + console + underrun, indexed, reject_xruns=True)
        for exit_pid in (b"446", b"445"):
            at = console.rindex(b"init: Service", 0, console.index(b"(pid " + exit_pid + b")"))
            noisy = console[:at] + underrun + console[at:]
            check_stereo(noisy, indexed, indexed=True)
            with self.assertRaisesRegex(ValueError, "XRUN"):
                check_stereo(noisy, indexed, reject_xruns=True)
        with self.assertRaises(ValueError):
            check_stereo(console, log, reject_xruns=True)
        for bad in (log, indexed.replace(packets[2], b""), indexed.replace(packets[3], packets[4]),
                    indexed.replace(b"frame=60001", b"frame=60002"), indexed.replace(b"unique=100", b"unique=99"),
                    indexed.replace(b"445 445 I MID4X10Audio: packet", b"445 444 I MID4X10Audio: packet")):
            with self.assertRaises(ValueError):
                check_stereo(console, bad, indexed=True)
        repeat = receiver + b"packet id=99 frame=%d\n" % (60001 + 99 * 441 + 4096)
        repeated = indexed.replace(stats, repeat + stats.replace(b"=0 ring4096=0 jumps=0 spacing=0",
                                                                 b"=1 ring4096=1 jumps=1 spacing=1"))
        with self.assertRaisesRegex(ValueError, "repeats=1 ring4096=1"):
            check_stereo(console, repeated, indexed=True)
        excess = log.replace(b"matched=80 span=110", b"matched=133 span=180").replace(
            b"consecutive=20", b"consecutive=27")
        with self.assertRaisesRegex(ValueError, "133 matching blocks for 100 sent"):
            check_stereo(console, excess, sustained=True, reject_drops=True)
        for old, new in ((b"matched=80", b"matched=79"), (b"span=110", b"span=70"),
                         (b"tail=1000", b"tail=5"), (b"consecutive=20", b"consecutive=19"),
                         (b"gaps=0", b"gaps=1"), (b"matched=80", b"matched=101")):
            with self.assertRaises(ValueError):
                check_stereo(console, log.replace(old, new), sustained=True)
        warning = b"12-19 10:02:15 1041 111 777 W AHAL_StreamAlsaMonoPipe: incomplete data sent, dropping 4096\n"
        noisy = log.replace(b"12-19 10:02:24", warning + b"12-19 10:02:24", 1)
        check_stereo(console, noisy, sustained=True)
        with self.assertRaisesRegex(ValueError, "dropped frames"):
            check_stereo(console, noisy, sustained=True, reject_drops=True)
        lines = console.splitlines(keepends=True)
        lines[-1], lines[-2] = lines[-2], lines[-1]
        with self.assertRaisesRegex(ValueError, "exited before"):
            check_stereo(b"".join(lines), log, sustained=True)

    def record_fixture(self):
        console = CONSOLE + b"OF: fdt: Machine model: linux,dummy-virt\n"
        console += b"""init: ... started service 'mid4x10-audio-wait' has pid 444
init: Service 'mid4x10-audio-wait' (pid 444) exited with status 0 oneshot
init: ... started service 'mid4x10-audio-test' has pid 445
init: ... started service 'mid4x10-audio-play' has pid 446
init: Service 'mid4x10-audio-test' (pid 445) exited with status 0 oneshot
init: Service 'mid4x10-audio-play' (pid 446) exited with status 0 oneshot
"""
        log = LOG + b"""
12-19 10:02:00 shell 444 444 I MID4X10Record: gate ready
12-19 10:02:01 1003 445 445 I MID4X10Record: Loopback input stimulus armed
12-19 10:02:02 shell 446 446 I MID4X10Record: AAudio input open AAUDIO_OK
12-19 10:02:03 shell 446 446 I MID4X10Record: AudioRecord start AAUDIO_OK
12-19 10:02:04 1041 111 123 D alsa_device_proxy: proxy_open(card:0 device:0 PCM_IN)
12-19 10:02:05 shell 446 446 I MID4X10Record: first input block via AudioRecord
12-19 10:02:19 1003 445 445 I MID4X10Record: ALSA 0,1 PCM_OUT rc=0 frames=88200 errno=0
12-19 10:02:38 shell 446 446 I MID4X10Record: blocks=3300 zero=3199 short=4 tones=99 unique=100 repeated=0 jumps=0 spacing=0 best=100 xruns=0
12-19 10:02:38 shell 446 446 I MID4X10Record: PASS AudioRecord indexed input
"""
        trigger = b"12-19 10:02:06 1003 445 445 I MID4X10Record: input ready, starting stimulus\n"
        drained = b"12-19 10:02:23 1003 445 445 I MID4X10Record: ALSA 0,1 PCM_OUT drained\n"
        synced = log.replace(b"12-19 10:02:19", trigger + b"12-19 10:02:19").replace(
            b"12-19 10:02:38", drained + b"12-19 10:02:38", 1)
        return console, log, synced, trigger, drained

    def test_record(self):
        console, log, synced, trigger, drained = self.record_fixture()
        check_record(console, log)
        check_record(console, synced, synchronized=True)
        for bad in (log, synced + trigger, synced.replace(drained, b""), synced.replace(trigger, b""),
                    synced.replace(trigger, b"") + trigger, drained + synced.replace(drained, b""),
                    synced.replace(drained, drained.replace(b"445 445", b"445 444"))):
            with self.assertRaises(ValueError):
                check_record(console, bad, synchronized=True)
        with self.assertRaises(ValueError):
            check_stereo(console, log)
        for old, new in ((b"dummy-virt", b"rk3126"), (b"status 0", b"status 1"), (b"pid 446", b"pid 445")):
            with self.assertRaises(ValueError):
                check_record(console.replace(old, new), log)
        for old, new in ((b"zero=3199", b"zero=3300"), (b"AAUDIO_OK", b"AAUDIO_ERROR_UNAVAILABLE"),
                         (b"unique=100", b"unique=99"), (b"PCM_IN", b"PCM_OUT"), (b"111 123", b"113 123"),
                         (b"xruns=0", b"xruns=1"), (b"88200", b"88199"), (b"446 446", b"446 447"),
                         (b"spacing=0", b"spacing=1"), (b"repeated=0", b"repeated=1"), (b"PASS", b"FAIL")):
            with self.subTest(field=old), self.assertRaises(ValueError):
                check_record(console, log.replace(old, new))

    def test_record_after_boot(self):
        console, _, synced, trigger, drained = self.record_fixture()
        console += b"init: ... started service 'zygote' has pid 77\n"
        stamp = b"12-19 10:01:00.001000 "
        fork = stamp + b"root 77 77 I Zygote  : System server process 88 has been created\n"
        system = stamp + b"1000 88 89 I UserController: "
        posted = system + b"Posting BOOT_COMPLETED user #0\n"
        done = system + b"Finished processing BOOT_COMPLETED for u0\n"
        history = stamp + b"shell 810 810 I MidRecordBoot: u0-broadcast-finished\n"
        idle = stamp + b"shell 811 811 I MidRecordBoot: cpu-idle-ready\n"
        markers = posted + done + history + idle
        before, gate = synced.split(b"12-19 10:02:00 ", 1)
        tail = stamp + gate
        log = fork + before + markers + tail
        check_record(console, log, after_boot=True)
        check_record(console, log.replace(done + history, history + done),
                     synchronized=True, after_boot=True)
        check_record(console, synced, synchronized=True)
        for missing in (fork, posted, done, history, idle, trigger, drained):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                check_record(console, log.replace(missing, b""), after_boot=True)
        for bad in (synced, log + idle, log + done, log.replace(done, done.replace(b" 88 ", b" 99 ")),
                    log.replace(b"for u0", b"for u10"), log.replace(b"unique=100", b"unique=99"),
                    log.replace(b"shell 810", b"1000 810"),
                    log.replace(markers, posted + history + idle + done),
                    log.replace(markers, history + posted + done + idle),
                    log.replace(idle, b"") + idle,
                    log + stamp + b"10000 120 120 I MidWebProbe: START\n",
                    log + stamp + b"1000 88 89 I am_proc_start: [0,120,10000,org.mid4x10.webprobe,activity]\n"):
            with self.assertRaises(ValueError):
                check_record(console, bad, after_boot=True)

    def test_record_boot_script(self):
        directory = Path(__file__).parent / "ram/audio_loopback/after_boot"
        rc = (directory / "mid4x10-audio-test.rc").read_text()
        script = (directory / "mid4x10-record-boot.sh").read_text()
        self.assertIn("init.svc.mid4x10-audio-wait=stopped && property:debug.mid4x10.record_boot=1\n"
                      "    start mid4x10-audio-test\n", rc)
        self.assertEqual(rc.count("start mid4x10-audio-test"), 1)
        subprocess.run(["sh", "-n"], input=script, text=True, check=True, timeout=5)

        # Exercise only the filter, without accessing an Android guest.
        program = script.split("    awk '", 1)[1].split("    '", 1)[0]
        record = """    Historical Broadcast #5:
      BroadcastRecord{abc android.intent.action.BOOT_COMPLETED/u0/0x2} to user 0
      Intent { act=android.intent.action.BOOT_COMPLETED flg=0x89000010 (has extras) }
      caller=null null pid=633 uid=1000 realCallingUid=1000
      dispatchTime=-7m18s533ms (+1s000ms since enq) finishTime=-1s343ms (+7m17s190ms since disp)
"""
        pending = record.replace("Historical Broadcast", "Pending  broadcast").replace(
            "finishTime=", "receiverTime=")

        def filtered(text):
            result = subprocess.run(["awk", program], input=text, text=True, capture_output=True, timeout=5)
            self.assertEqual((result.stdout, result.stderr), ("", ""))
            return result.returncode

        self.assertEqual(filtered(record), 0)
        self.assertEqual(filtered(pending.replace("/u0/", "/u10/") + record), 0)
        for bad in ("", pending, pending + record, record.replace("/u0/", "/u10/"),
                    record.replace("to user 0", "to user 10"), record.replace("uid=1000 ", "uid=10000 "),
                    record.replace(".BOOT_COMPLETED", ".LOCKED_BOOT_COMPLETED"),
                    record.replace("flg=", "pkg=com.example flg="), record.replace("flg=", "cmp=x/y flg="),
                    record.replace("finishTime=", "receiverTime="), record + "DUMP_FAILED\n",
                    "DUMP TIMEOUT\n" + record, "Permission Denial\n" + record):
            with self.subTest(dump=bad):
                self.assertEqual(filtered(bad), 1)

        # 15%, 14%, 15%, 15% idle. The second sample must restart the count.
        mock = """i=0
ticks=100
idle=0
sleep() { :; }
sample() {
    ticks=$((ticks+100))
    i=$((i+1))
    case "$i" in
      1|3|4) idle=$((idle+15)) ;;
      2) idle=$((idle+14)) ;;
      *) exit 55 ;;
    esac
}
"""
        loop = script[script.index("quiet=0"):script.index("log -p i -t MidRecordBoot cpu-idle-ready")]
        subprocess.run(["sh"], input=mock + loop + '[ "$i" -eq 4 ]\n', text=True, check=True, timeout=5)

    def test_record_fixture(self):
        from android.build_audio_loopback import SOURCE, service_config
        default = (SOURCE / "mid4x10-audio-test.rc").read_text()
        self.assertEqual(service_config(False), default)
        record = service_config(True)
        self.assertEqual(record.count(" vm-record\n"), 1)
        early = "on property:init.svc.bootanim=running && property:init.svc.audioserver=running\n"
        late = "on property:sys.boot_completed=1\n"
        self.assertIn(early, default)
        self.assertNotIn(early, record)
        self.assertEqual(record.count(late), 1)
        self.assertIn(late + "    start mid4x10-audio-wait\n", record)
        self.assertEqual(record.replace(late, early).replace(" vm-record\n", "\n"), default)

    def test_setup(self):
        check_audio_boot(CONSOLE, LOG, loopback=True)
        for bad in (CONSOLE * 2, CONSOLE.replace(b"index=0", b"index=1"),
                    CONSOLE + b"avc:  denied { write } name=memfd:MessageQueue",
                    CONSOLE + b"init: Service 'audioserver' (pid 222) received SIGKILL",
                    CONSOLE.replace(b"uid=1041", b"uid=1000")):
            with self.assertRaises(ValueError):
                check_audio_boot(bad, LOG, loopback=True)

    def test_missing_or_unrelated_streams(self):
        for bad in (LOG.replace(b"IN_MICROPHONE", b"IN_SUBMIX"), LOG.replace(b"tid=444", b"tid=333"),
                    LOG.replace(b"111 111", b"112 112"), LOG.replace(b"44100", b"48000"),
                    LOG.replace(b"setMasterMute: default: 0", b"setMasterMute: default: 1"),
                    LOG.replace(b"[default] openInput", b"[r_submix] openInput"),
                    LOG + b"12-19 10:00:12 1041 111 111 E AHAL_Stream: command FMQ is invalid"):
            with self.assertRaises(ValueError):
                check_audio_boot(CONSOLE, bad)

    def test_boot_sound_requires_service(self):
        console = CONSOLE + b"init: ... started service 'bootanim' has pid 555\n"
        prefix = b"12-19 10:00:15 1003 555 556 "
        log = (prefix + b"D audioplay: found audio.wav, creating playback engine\n"
               + prefix + b"D audioplay: playing clip for part0, size=88244\n")
        check_clip_request(console, log)
        for bad in (log.replace(b"555", b"666"), log.replace(b"88244", b"99999"),
                    log + prefix + b"W audioplay: Audio service is not ready yet, ignore creating playback engine",
                    log + prefix + b"E audioplay: cannot play clip (nil) without a player"):
            with self.assertRaises(ValueError):
                check_clip_request(console, bad)

    def test_low_rate_clip(self):
        data = low_rate_clip()
        self.assertEqual(data, low_rate_clip())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(archive.read("desc.txt"), b"192 32 10\np 0 29 pulse\n")
            self.assertEqual(archive.namelist(), ["desc.txt", "pulse/000.png", "pulse/001.png", "pulse/002.png"])
            self.assertTrue(all(info.compress_type == zipfile.ZIP_STORED for info in archive.infolist()))
            frames = {archive.read(name) for name in archive.namelist()[1:]}
            self.assertEqual(len(frames), 3)
            for frame in frames:
                self.assertEqual(frame[16:24], b"\0\0\0\xc0\0\0\0\x20")

    def test_private_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "bootanimation.zip"
            boot_clip(output)
            with self.assertRaises(FileExistsError):
                boot_clip(output)
            with zipfile.ZipFile(output) as archive:
                self.assertTrue(all(x.compress_type == zipfile.ZIP_STORED for x in archive.infolist()))
                self.assertEqual(archive.read("desc.txt"), b"1024 600 2\np 0 0 part0\n")
                self.assertNotEqual(archive.read("part0/000.png"), archive.read("part0/001.png"))
                with wave.open(io.BytesIO(archive.read("part0/audio.wav"))) as wav:
                    self.assertEqual(wav.getparams()[:4], (2, 2, 44100, 22050))
                    samples = wav.readframes(22050)
                    self.assertNotEqual(samples[::4], samples[2::4])
        with self.assertRaises(ValueError):
            boot_clip(Path(__file__).with_suffix(".zip"))
