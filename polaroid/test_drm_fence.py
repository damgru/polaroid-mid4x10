"""Inject fence timeouts in the Android 17 state manager on the host."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.getenv("FENCE_AOSP"), "set FENCE_AOSP to the pristine Android 17 checkout")
class FenceTest(unittest.TestCase):
    def test_retirement(self):
        helpers = Path(__file__).resolve().parent / "android"
        relative = Path("drm/DrmAtomicStateManager.cpp")
        source = Path(os.environ["FENCE_AOSP"]) / "external/drm_hwcomposer" / relative
        with tempfile.TemporaryDirectory() as output:
            work = Path(output)
            copy = work / relative
            copy.parent.mkdir()
            copy.write_bytes(source.read_bytes())
            for patched in (False, True):
                if patched:
                    subprocess.run(["git", "apply", helpers / "mid4x10-vm-fence.patch"], cwd=work, check=True)
                text = copy.read_text()
                wait = text.index("void DrmAtomicStateManager::WaitLastFrame()")
                clean = text.index("void DrmAtomicStateManager::CleanFailedCommit()", wait)
                stop = text.index("void DrmAtomicStateManager::StopThread()")
                test = text.index("bool DrmAtomicStateManager::TestAtomicCommit(", stop)
                (work / "methods.inc").write_text(text[wait:clean] + text[stop:test])
                # Keep the actual pre-submit check. Replace only the KMS submission.
                start = text.index("  WaitLastFrame();", clean)
                end = text.index("  bool nonblock =", start)
                (work / "submit.inc").write_text(text[start:end])
                subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-pthread",
                                "-I", work, helpers / "test_drm_fence.cpp", "-o", work / "fence"], check=True)
                for case in (["foreground", "helper", "race", "stop"] if patched else ["foreground", "helper"]):
                    with self.subTest(patched=patched, case=case):
                        result = subprocess.run([work / "fence", case], timeout=5)
                        self.assertEqual(result.returncode, 0 if patched else 10)
