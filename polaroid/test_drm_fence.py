"""Inject fence timeouts in the Android 17 state manager on the host."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class ComposerImageTest(unittest.TestCase):
    def test_render_pair(self):
        from qemu_early import check_render_pair, early
        kernel = b"MID4X10 QEMU Rockchip render node enabled"
        client = b"QEMU Rockchip render client: guarded PRIME imports"
        check_render_pair(kernel, client)
        for image, library in ((b"", client), (kernel, b""), (b"", b""),
                               (kernel, b"Lima render client: guarded PRIME imports")):
            with self.assertRaises(ValueError):
                check_render_pair(image, library)
        with self.assertRaisesRegex(ValueError, "render check requires"):
            early(Path("unused"), dw_require_render=True)

    def test_isolation(self):
        from qemu_early import early
        from tee_image import stage
        with self.assertRaisesRegex(ValueError, "requires --dw-desktop"):
            early(Path("unused"), dw_fence_composer=Path("hwc"))
        with self.assertRaisesRegex(ValueError, "LVDS VM runtime"):
            stage(None, None, None, None, fence_composer=Path("hwc"))

    @unittest.skipUnless(os.getenv("FENCE_IMAGE") and os.getenv("FENCE_BINARY"),
                         "needs the original VM image and experimental service")
    def test_candidate(self):
        from audit_image import Ext4
        from tee_image import fence_service_bytes
        from unittest.mock import patch
        fs = Ext4(Path(os.environ["FENCE_IMAGE"]))
        path = Path(os.environ["FENCE_BINARY"])
        data = fence_service_bytes(fs, path)
        self.assertIn(b"Prior frame still pending", data)
        self.assertIn(b"requesting blocking replacement", data)
        with patch.object(fs, "label", return_value=b"u:object_r:vendor_file:s0"):
            with self.assertRaisesRegex(ValueError, "label"):
                fence_service_bytes(fs, path)
        with patch.object(fs, "contents", return_value=data):
            with self.assertRaisesRegex(ValueError, "base"):
                fence_service_bytes(fs, path)
        with tempfile.TemporaryDirectory() as output:
            changed = Path(output) / "hwc"
            changed.write_bytes(data[:-1])
            with self.assertRaisesRegex(ValueError, "candidate"):
                fence_service_bytes(fs, changed)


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
            copy.with_suffix(".h").write_bytes(source.with_suffix(".h").read_bytes())
            for revision in range(4):
                patched = revision != 0
                if revision == 1:
                    subprocess.run(["git", "apply", helpers / "mid4x10-vm-fence.patch"], cwd=work, check=True)
                if revision == 2:
                    subprocess.run(["git", "apply", helpers / "mid4x10-vm-missing-fence.patch"],
                                   cwd=work, check=True)
                if revision == 3:
                    subprocess.run(["git", "apply", helpers / "mid4x10-vm-late-fence.patch"],
                                   cwd=work, check=True)
                text = copy.read_text()
                wait = text.index("void DrmAtomicStateManager::WaitLastFrame()")
                clean = text.index("void DrmAtomicStateManager::CleanFailedCommit()", wait)
                stop = text.index("void DrmAtomicStateManager::StopThread()")
                test = text.index("bool DrmAtomicStateManager::TestAtomicCommit(", stop)
                execute = text.index("std::optional<AtomicCommitResult> DrmAtomicStateManager::ExecuteAtomicCommit(")
                end = text.index("bool DrmAtomicStateManager::IsActive()", execute)
                (work / "methods.inc").write_text(text[wait:clean] + text[stop:test] + text[execute:end])
                # Keep the actual resource replacement after a successful blocking ioctl.
                start = text.index("  } else {", text.index("    cv_.notify_all();", clean))
                end = text.index("  return result;", start)
                (work / "blocking.inc").write_text(text[start + len("  } else "):end])
                subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-pthread",
                                "-I", work, helpers / "test_drm_fence.cpp", "-o", work / "fence"], check=True)
                cases = ["foreground", "helper"]
                if patched:
                    cases += ["race", "stop", "late", "invalid", "missing"]
                if revision >= 2:
                    cases += ["static", "broken"]
                if revision == 3:
                    cases += ["retry-stop", "retry-race"]
                for case in cases:
                    with self.subTest(revision=revision, case=case):
                        result = subprocess.run([work / "fence", case], timeout=5)
                        expected = 11 if revision == 1 and case == "missing" else (0 if patched else 10)
                        if revision == 2 and case == "static":
                            expected = 12  # The worker slept until another submission.
                        self.assertEqual(result.returncode, expected)


class TlbDesktopTest(unittest.TestCase):
    def test_require_render_in_selected_kernel_and_compressed_payload(self):
        import gzip
        from monitor_slot import RENDER_MARKER, TLB_MARKER, check_tlb_desktop

        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            root = build / "arch/arm/boot"
            root.mkdir(parents=True)
            image = root / "Image"
            zimage = root / "zImage"
            self.assertFalse(check_tlb_desktop(build))
            image.write_bytes(b"older guest")
            self.assertFalse(check_tlb_desktop(build))
            image.write_bytes(TLB_MARKER)
            with self.assertRaisesRegex(ValueError, "missing Rockchip render node"):
                check_tlb_desktop(build)
            raw = TLB_MARKER + b"\0" + RENDER_MARKER
            image.write_bytes(raw)
            for stale in (b"other", gzip.compress(raw)[:-4], gzip.compress(TLB_MARKER),
                          gzip.compress(raw + b"extra")):
                zimage.write_bytes(b"ARM boot stub" + stale)
                with self.assertRaises(ValueError):
                    check_tlb_desktop(build)
            zimage.write_bytes(b"ARM boot stub" + gzip.compress(raw) + b"tail")
            self.assertTrue(check_tlb_desktop(build))
