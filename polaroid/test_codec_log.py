"""Synthetic ARM AVC probe log, including a separate decoding thread."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

from check_codec_probe import check_install, installed_path, passed


STAMP = b"01-02 01:02:03.123456  "
START = (STAMP + b"1000   98   99 I am_proc_start: [0,182,10075,org.mid4x10.codecprobe,"
         b"next-top-activity,{org.mid4x10.codecprobe/org.mid4x10.codecprobe.Probe}]\n")
MAIN = STAMP + b"10075   182   182 I MidCodecProbe: START\n"
WORK = STAMP + b"10075   182   195 I MidCodecProbe: "
ROWS = [WORK + msg + b"\n" for msg in (
    b"DECODER c2.android.avc.decoder", b"FRAME index=0 ptsUs=1000000", b"FRAME index=1 ptsUs=1100000",
    b"FRAME index=2 ptsUs=1200000", b"FRAME index=3 ptsUs=1300000", b"PASS AVC_YUV420_EOS")]
GOOD = START + MAIN + b"".join(ROWS)
CHAIN_WORK = WORK.replace(b"MidCodecProbe", b"MidChainProbe")
CHAIN_FRAMES = [CHAIN_WORK + f"FRAME index={i} ptsUs={pts}\n".encode()
                for i, pts in enumerate(range(1_000_000, 2_280_000, 40_000))]
CHAIN_LOG = (START + MAIN.replace(b"MidCodecProbe", b"MidChainProbe")
             + CHAIN_WORK + b"DECODER c2.android.avc.decoder\n"
             + b"".join(CHAIN_FRAMES) + CHAIN_WORK + b"PASS AVC_CHAIN_YUV420_EOS\n")


class CodecLogTest(unittest.TestCase):
    def test_install_from_user_data(self):
        boot = STAMP + b"1000 98 99 I UserController: Finished processing BOOT_COMPLETED for u0\n"
        folder = "/app/~~" + "A" * 22 + "==/org.mid4x10.codecprobe-" + "B" * 22 + "=="
        report = (b"installing\nSuccess\npackage:/data" + folder.encode() + b"/base.apk\nlaunching\n"
                  b"Starting: Intent { cmp=org.mid4x10.codecprobe/.Probe }\ndispatched\n")
        self.assertEqual(installed_path(report), folder + "/base.apk")
        surface = report.replace(b"cmp=", b"act=org.mid4x10.codecprobe.SURFACE cmp=")
        self.assertEqual(installed_path(surface, surface=True), folder + "/base.apk")
        chain = report.replace(b"cmp=", b"act=org.mid4x10.codecprobe.CHAIN cmp=")
        self.assertEqual(installed_path(chain, chain=True), folder + "/base.apk")
        for bad in (report, surface, chain.replace(b"cmp=", b"act=org.mid4x10.codecprobe.SURFACE cmp=")):
            with self.assertRaises(ValueError):
                installed_path(bad, chain=True)
        for kwargs in ({}, {"surface": True}, {"chain": True, "surface": True}):
            with self.assertRaises(ValueError):
                installed_path(chain, **kwargs)
        with self.assertRaises(ValueError):
            installed_path(surface)
        with self.assertRaises(ValueError):
            installed_path(report, surface=True)
        for bad in (report.replace(b"Success", b"Failure"), report.replace(b"/data/", b"/system/"),
                    report.replace(b"~~AA", b"~~.."), report.replace(b".Probe", b".Other"),
                    report.replace(b"dispatched", b""), report * 2):
            with self.assertRaises(ValueError):
                installed_path(bad)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "data.raw"
            image = root / "volume"
            apk = image / folder[1:] / "base.apk"
            apk.parent.mkdir(parents=True)
            apk.write_bytes(b"fixture")
            status = image / "local/tmp/install-codec.txt"
            status.parent.mkdir(parents=True)
            status.write_bytes(report)
            subprocess.run(["mkfs.ext4", "-q", "-d", image, data, "16M"], check=True, capture_output=True)
            check_install(data, b"fixture", boot + GOOD)
            for log in (GOOD, GOOD + boot, boot + GOOD + START, boot + GOOD.replace(b"PASS", b"FAIL")):
                with self.assertRaises(ValueError):
                    check_install(data, b"fixture", log)
            with self.assertRaisesRegex(ValueError, "differs"):
                check_install(data, b"changed", boot + GOOD)

            status.write_bytes(surface)
            surface_data = root / "surface.raw"
            subprocess.run(["mkfs.ext4", "-q", "-d", image, surface_data, "16M"], check=True, capture_output=True)
            request = STAMP + b"shell 163 163 I VMcheck : starting surface probe on AIDL\n"
            rendered = GOOD.replace(b"MidCodecProbe", b"MidSurfaceProbe").replace(
                b"AVC_YUV420_EOS", b"AVC_SURFACE_PIXELCOPY_EOS")
            check_install(surface_data, b"fixture", boot + request + rendered, surface=True)
            for log in (boot + rendered, boot + request + GOOD, boot + request + rendered.replace(b"PASS", b"FAIL")):
                with self.assertRaises(ValueError):
                    check_install(surface_data, b"fixture", log, surface=True)

            status.write_bytes(chain)
            chain_data = root / "chain.raw"
            subprocess.run(["mkfs.ext4", "-q", "-d", image, chain_data, "16M"], check=True, capture_output=True)
            check_install(chain_data, b"fixture", boot + CHAIN_LOG, chain=True)
            for log in (CHAIN_LOG, boot + GOOD, boot + CHAIN_LOG.replace(b"PASS", b"FAIL")):
                with self.assertRaises(ValueError):
                    check_install(chain_data, b"fixture", log, chain=True)
            with self.assertRaises(ValueError):
                check_install(chain_data, b"fixture", boot + GOOD)
            with self.assertRaises(ValueError):
                check_install(data, b"fixture", boot + CHAIN_LOG, chain=True)

    def test_android_shell_install_stdin(self):
        # Android 17 parses an explicit trailing "-" as an unknown option.
        from prepare_vm_copy import codec_script
        script = codec_script().decode()
        self.assertEqual(script, (Path(__file__).parent / "ram/install_codec.sh").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "windows.txt").write_text("  mCurrentFocus=Window{1 u0 com.android.launcher3/.Launcher}\n")
            (root / "fixture").write_bytes(b"fixture")
            body = script.replace("/data/local/tmp/", "./").replace("/system/etc/mid4x10-codec.bin", "./fixture")
            shim = """ready=0
getenforce() { echo Enforcing; }
getprop() { echo 37; }
id() { echo 2000; }
am() { echo 0; }
cmd() {
    case "$*" in
        "package list packages --user 0 org.mid4x10.codecprobe") return 0 ;;
        "package install --user 0 -S 7") cmp - fixture || return 1; echo Success ;;
        "package path --user 0 org.mid4x10.codecprobe") echo package:fixture ;;
        "activity start --user 0 -n org.mid4x10.codecprobe/.Probe") echo started ;;
        "activity start --user 0 -n org.mid4x10.codecprobe/.Probe -a org.mid4x10.codecprobe.CHAIN") echo chain ;;
        "activity start --user 0 -n org.mid4x10.codecprobe/.Probe -a org.mid4x10.codecprobe.SURFACE") echo surface ;;
        *) return 1 ;;
    esac
}
"""
            subprocess.run(["sh"], input=shim + body, text=True, cwd=root, check=True)
            self.assertEqual((root / "install-codec.txt").read_text().splitlines(),
                             ["installing", "Success", "package:fixture", "launching", "started", "dispatched"])

            with self.assertRaises(ValueError):
                codec_script(surface=True, chain=True)
            body = codec_script(chain=True).decode().replace("/data/local/tmp/", "./").replace(
                "/system/etc/mid4x10-codec.bin", "./fixture")
            subprocess.run(["sh"], input=shim + body, text=True, cwd=root, check=True)
            self.assertEqual((root / "install-codec.txt").read_text().splitlines(),
                             ["installing", "Success", "package:fixture", "launching", "chain", "dispatched"])

            body = codec_script(surface=True).decode().replace("/data/local/tmp/", "./").replace(
                "/system/etc/mid4x10-codec.bin", "./fixture")
            shim += 'log() { [ "$*" = "-t VMcheck starting surface probe on AIDL" ] && echo request; }\n'
            subprocess.run(["sh"], input=shim + body, text=True, cwd=root, check=True)
            self.assertEqual((root / "install-codec.txt").read_text().splitlines(),
                             ["installing", "Success", "package:fixture", "launching", "request", "surface", "dispatched"])

    @unittest.skipUnless(os.getenv("DW_INSTALL_REJECT"), "needs the failed ARM package install guest")
    def test_install_option_rejection_after_audio_timeout(self):
        from audit_image import Ext4
        from board_sd import vm_logcat
        data = Path(os.environ["DW_INSTALL_REJECT"]) / "data.raw"
        report = Ext4(data).contents("/local/tmp/install-codec.txt")
        self.assertIn(b"IllegalArgumentException: Unknown option -\n", report)
        with self.assertRaises(ValueError):
            installed_path(report)
        log = vm_logcat(data)
        timeout = log.index(b"TimeCheck timeout for IAudioPolicyService::setStreamVolumeIndex")
        abort = log.index(b"Fatal signal 6", timeout)
        self.assertLess(abort, log.index(b"Finished processing BOOT_COMPLETED for u0"))
        self.assertNotIn(b"MidCodecProbe: START", log)

    @unittest.skipUnless(os.getenv("DW_INSTALL_NO_AIDL"), "needs the pre-AIDL software VM trial")
    def test_installed_activity_without_avc(self):
        from audit_image import Ext4, codec2_properties
        from board_sd import vm_logcat
        from check_codec_probe import check_package
        from prepare_vm_copy import CODEC_PATH
        root = Path(os.environ["DW_INSTALL_NO_AIDL"])
        source = Ext4(root / "system.raw")
        self.assertEqual(codec2_properties(source), [])
        fixture = source.contents(CODEC_PATH)
        data = root / "data.raw"
        log = vm_logcat(data)
        check_package(data, fixture, log)
        self.assertIn(b"MidCodecProbe: START", log)
        self.assertIn(b"Codec with name 'c2.android.avc.decoder' is not found", log)
        self.assertIn(b"MidCodecProbe: FAIL configure IllegalArgumentException", log)
        with self.assertRaisesRegex(ValueError, "decoder test"):
            check_install(data, fixture, log)

    def test_valid(self):
        self.assertTrue(passed(GOOD))
        self.assertTrue(passed(GOOD.replace(b"next-top-activity", b"activity")
                              .replace(b"/org.mid4x10.codecprobe.", b"/.")))

    def test_surface_requires_post_boot_pixelcopy_and_distinct_tag(self):
        boot = STAMP + b"1000 98 99 I UserController: Finished processing BOOT_COMPLETED for u0\n"
        request = STAMP + b"shell 163 163 I VMcheck : starting surface probe on AIDL\n"
        run = GOOD.replace(b"MidCodecProbe", b"MidSurfaceProbe").replace(
            b"AVC_YUV420_EOS", b"AVC_SURFACE_PIXELCOPY_EOS")
        log = boot + request + run
        self.assertTrue(passed(log, surface=True))
        self.assertFalse(passed(log))
        for bad in (boot + request + GOOD, request + boot + run, boot + run, request + run,
                    log + MAIN, log.replace(b"MidSurfaceProbe", b"MidCodecProbe", 1),
                    log.replace(b"1100000", b"1100001"), log.replace(b"PASS", b"FAIL")):
            self.assertFalse(passed(bad, surface=True))

    def test_chain_order_timestamps_and_identity(self):
        self.assertTrue(passed(CHAIN_LOG, chain=True))
        self.assertFalse(passed(CHAIN_LOG))
        self.assertFalse(passed(GOOD, chain=True))
        self.assertFalse(passed(CHAIN_LOG, surface=True, chain=True))
        self.assertFalse(passed(CHAIN_LOG, basic_input=True, chain=True))
        before, after = CHAIN_FRAMES[15:17]
        for bad in (CHAIN_LOG.replace(CHAIN_FRAMES[-1], b""), CHAIN_LOG.replace(after, after * 2),
                    CHAIN_LOG.replace(before + after, after + before), CHAIN_LOG.replace(b"2240000", b"2240001"),
                    CHAIN_LOG.replace(after, after.replace(b"195", b"197")),
                    CHAIN_LOG.replace(b"avc.decoder", b"hevc.decoder"),
                    CHAIN_LOG.replace(b"MidChainProbe", b"MidSurfaceProbe", 1),
                    CHAIN_LOG.replace(b"AVC_CHAIN_YUV420_EOS", b"AVC_YUV420_EOS"),
                    CHAIN_LOG.replace(b"PASS", b"FAIL"), CHAIN_LOG + MAIN):
            self.assertFalse(passed(bad, chain=True))

    def test_chain_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "logcat"
            log.write_bytes(CHAIN_LOG)
            cmd = [sys.executable, "-B", Path(__file__).with_name("check_codec_probe.py"), "--chain", log]
            self.assertEqual(subprocess.check_output(cmd), b"PASS AVC_CHAIN_YUV420_EOS\n")
            result = subprocess.run([*cmd, "--surface"], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"--surface", result.stderr)
            log.write_bytes(GOOD)
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)

    def test_basic_input(self):
        pool = (STAMP + b"10075   182   199 D CCodecBufferChannel: [c2.android.avc.decoder#213] "
                b"Using basic input block pool with poolID 0 => got 0 - OK (0)\n")
        log = GOOD.replace(MAIN, MAIN + pool)
        self.assertTrue(passed(log, basic_input=True))
        chain = CHAIN_LOG.replace(CHAIN_WORK, pool + CHAIN_WORK, 1)
        self.assertTrue(passed(chain, chain=True, basic_input=True))
        for bad in (b"", pool * 2, pool.replace(b"got 0", b"got 1"),
                    pool.replace(b"182", b"183"), pool.replace(b"10075", b"10076"),
                    pool.replace(b"avc", b"hevc"), pool.replace(b"OK (0)", b"BAD (1)"),
                    pool.replace(b"Using basic", b"Created")):
            self.assertFalse(passed(log.replace(pool, bad), basic_input=True))
        self.assertFalse(passed(GOOD + pool, basic_input=True))

    def test_restart_or_failure(self):
        for suffix in (START, START.replace(b"182", b"217").replace(b"next-top-activity", b"service"),
                       b"am_anr  : [0,182,org.mid4x10.codecprobe,",
                       b"am_crash: [182,0,org.mid4x10.codecprobe,",
                       WORK.replace(b" I ", b" E ") + b"FAIL eos IllegalStateException\n"):
            self.assertFalse(passed(GOOD + suffix))

    def test_order_and_identity(self):
        for item in (START, MAIN, *ROWS):
            self.assertFalse(passed(GOOD.replace(item, b"")))
            self.assertFalse(passed(GOOD.replace(item, item + item)))
        self.assertFalse(passed(GOOD.replace(ROWS[2] + ROWS[3], ROWS[3] + ROWS[2])))
        for before, after in ((b"1100000", b"1100001"), (b"195", b"182"), (b"10075", b"10076"),
                              (b"182", b"191"), (b"195", b"197"), (b" I ", b" E ")):
            self.assertFalse(passed(GOOD.replace(ROWS[2], ROWS[2].replace(before, after))))
        self.assertFalse(passed(GOOD.replace(b"195", b"182")))

    def test_rotated_logs(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end = Path(temp) / "old", Path(temp) / "new"
            start.write_bytes(START + MAIN + b"private-sentinel\n")
            end.write_bytes(b"".join(ROWS))
            script = Path(__file__).with_name("check_codec_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, *files], capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)
