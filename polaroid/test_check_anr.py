"""Synthetic ARM32 samples with no captured trace data."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import check_anr as check
else:
    import check_anr as check


SAMPLE = """Subject: Process ProcessRecord{abc 10:com.android.systemui/u0a1} failed to complete startup
private-canary
proc 10
context binder
  thread 10: test
    outgoing transaction 27: 0 from 10:10 to 11:12 code 44 flags 10 pri 0 elapsed 4ms
    transaction complete

----- pid 10 at now -----
Cmd line: com.android.systemui
ABI: 'arm'
"main" prio=5 tid=1 Native
  | sysTid=10 nice=0
  native: #00 pc 00000001  libbinder.so (android::IPCThreadState::transact+1)
  native: #01 pc 00000002  libgui.so (android::gui::BpSurfaceComposer::getGpuContextPriority+2)
  at android.view.SurfaceControl.getGPUContextPriority(SurfaceControl.java:1)
  at com.android.systemui.application.impl.SystemUIApplicationImpl.onCreate(unavailable:1)

----- end 10 -----
----- Waiting Channels: pid 10 at now -----
Cmd line: com.android.systemui
----- end 10 -----
proc 11
context binder
  thread 12: test
    incoming transaction 27: 0 from 10:10 to 11:12 code 44 flags 10 pri 0 elapsed 7ms node 1

----- pid 11 at now -----
Cmd line: /system/bin/surfaceflinger
ABI: 'arm'
"binder:11_1" sysTid=12
    #00 pc 00000001  libc.so (pthread_cond_wait+1)
    #01 pc 00000002  surfaceflinger (RenderEngineThreaded::getContextPriority()+1)
    #02 pc 00000003  surfaceflinger (SurfaceComposerAIDL::getGpuContextPriority(int*)+1)
    #03 pc 00000004  surfaceflinger (BnSurfaceComposer::onTransact(int)+1)

"RenderEngine" sysTid=13
    #00 pc 00001234  /system/vendor/lib/libgallium_dri.so (BuildId: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa)

----- end 11 -----
"""
HEADERS = "Class: ELF32\nMachine: ARM\nBuild ID: " + "a" * 40
SYMBOLS = "get_texel_2d_no_border\n/private-canary/gallium/drivers/softpipe/sp_tex_sample.c:123"


class TestANR(unittest.TestCase):
    def test_trace(self):
        for prefix in ("/system/vendor/", "/vendor/"):
            self.assertEqual(check.evidence(SAMPLE.replace("/system/vendor/", prefix)),
                             ("00001234", "a" * 40))

    def test_reject_incomplete_or_unrelated(self):
        for original, replacement in [
                ("incoming transaction 27", "incoming transaction 28"),
                ("flags 10", "flags 11"),
                ("thread 12:", "thread 14:"),
                ("elapsed 7ms", "elapsed 3ms"),
                ("sysTid=12", "sysTid=99"),
                ("sysTid=10", "sysTid=99"),
                ("'arm'", "'arm64'"),
                ("com.android.systemui/", "com.android.settings/"),
                ("IPCThreadState::transact", "unrelated"),
                ("BpSurfaceComposer::getGpuContextPriority", "unrelated"),
                ("RenderEngineThreaded::getContextPriority", "unrelated"),
                ("    #02 pc", '"another" sysTid=50\n    #02 pc'),
                ('"RenderEngine"', '"unrelated"'),
                ("#00 pc 00001234", "#01 pc 00001234"),
                ("----- end 11 -----", ""),
                ("private-canary", SAMPLE)]:
            with self.subTest(original=original):
                self.assertIn(original, SAMPLE)
                with self.assertRaises(check.Missing):
                    check.evidence(SAMPLE.replace(original, replacement))

    def run_cli(self, trace, *extra):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "private-canary"
            path.write_text(trace)
            out = io.StringIO()
            with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
                status = check.main([str(path), *extra])
            self.assertNotIn("private-canary", out.getvalue())
            self.assertNotIn("00001234", out.getvalue())
            self.assertNotIn("a" * 40, out.getvalue())
            return status, out.getvalue()

    def test_without_symbols(self):
        status, text = self.run_cli(SAMPLE)
        self.assertEqual(status, 0)
        self.assertIn("not checked", text)
        self.assertEqual(self.run_cli("private-canary")[0], 1)

    @patch.object(check, "tool")
    def test_symbols(self, tool):
        for header, symbol, expected in [
                (HEADERS, SYMBOLS, 0),
                (HEADERS, "exec_vector_binary\n/private-canary/gallium/auxiliary/tgsi/tgsi_exec.c:12", 0),
                (HEADERS, SYMBOLS.replace("get_texel_2d_no_border", "exec_vector_binary"), 1),
                (HEADERS.replace("ARM", "AArch64"), SYMBOLS, 1),
                (HEADERS.replace("aaaa", "bbbb"), SYMBOLS, 1),
                (HEADERS, SYMBOLS.replace("softpipe", "other"), 1),
                (HEADERS, SYMBOLS.replace("get_texel", "not_texel"), 1)]:
            tool.side_effect = [header, symbol]
            status, text = self.run_cli(SAMPLE, "--mesa", "private-canary")
            self.assertEqual(status, expected)
            self.assertEqual("verified" in text, expected == 0)
        tool.side_effect = OSError("private-canary")
        self.assertEqual(self.run_cli(SAMPLE, "--mesa", "private-canary")[0], 2)


if __name__ == "__main__":
    unittest.main()
