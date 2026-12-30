"""Regression checks for the optional Android Wi-Fi kernel profile and SD readback."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from check_stock import BOOT, PAGE
from check_wifi_sd import check_payload
from sd_boot import sd_bootconfig


class WifiSdTest(unittest.TestCase):
    def test_exact_kernel_and_ramdisk(self):
        uid = "12345678-9abc-4def-8123-456789abcdef"
        kernel, payload = b"kernel", b"guard and radio modules"
        blob = sd_bootconfig(payload, uid)
        slot = bytearray(BOOT)
        slot[:8] = b"ANDROID!"
        struct.pack_into("<III", slot, 8, len(kernel), 0, len(blob))
        struct.pack_into("<I", slot, 36, PAGE)
        slot[PAGE:PAGE + len(kernel)] = kernel
        slot[2 * PAGE:2 * PAGE + len(blob)] = blob
        check_payload(slot, kernel, payload, uid)
        for offset in (0, 8, 16, 36, PAGE, 2 * PAGE, 2 * PAGE + len(blob) - 1):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                bad = slot.copy()
                bad[offset] ^= 1
                check_payload(bad, kernel, payload, uid)

    def test_build_rejects_incompatible_inputs_before_copy(self):
        script = Path(__file__).resolve().parent / "kernel/build-sd.sh"
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "linux"
            out = Path(tmp) / "out"
            drm = src / "drivers/gpu/drm/rockchip"
            drm.mkdir(parents=True)
            (drm / "rockchip_lvds.c").write_text("polaroid,midb147pce51")
            (drm / "rockchip_drm_vop.c").write_text("VOP_REG_SET(vop, output, axi_mmu_en, !!priv->domain)")
            for profile, reason in (("--network", "non-VM Android"), ("--android", "sha256sum")):
                with self.subTest(profile=profile):
                    result = subprocess.run([script, "--wifi", profile, src, out],
                                            text=True, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(reason, result.stderr)
                    self.assertFalse(out.exists())
                    self.assertFalse(Path(str(out) + ".wifi-linux").exists())
