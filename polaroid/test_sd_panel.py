"""Guard the opt-in display variant of the Android SD handoff."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from sd_boot import board_tree
from sd_panel import OUTPUTS, check_drm, check_panel, enable_panel, text


class SdPanelTest(unittest.TestCase):
    def test_require_rockchip_drm(self):
        lines = [b"2007c000.gpio: probed", b"1010e000.vop: Adding to iommu group 0",
                 b"rockchip-drm display-subsystem: bound 1010e000.vop (ops)",
                 b"rockchip-drm display-subsystem: bound lvds (ops)",
                 b"[drm] Initialized rockchip 1.0.0 for display-subsystem on minor 0"]
        check_drm(b"\n".join(lines))
        for index in range(len(lines)):
            with self.subTest(missing=index), self.assertRaises(ValueError):
                check_drm(b"\n".join(lines[:index] + lines[index + 1:]))
        for fault in (b"1010e300.iommu: Error during raw reset", b"Disable stall request timed out",
                      b"Failed to attached device 1010e000.vop to IOMMU_mapping"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check_drm(b"\n".join(lines + [fault]))

    @unittest.skipUnless(os.getenv("PANEL_BUILD") and os.getenv("STOCK_DTB"), "needs SD build and stock DTB")
    def test_private_panel_tree(self):
        build, stock = (Path(os.environ[key]) for key in ("PANEL_BUILD", "STOCK_DTB"))
        source = build / "rk3126-midb147pce51-sd.dtb"
        original = source.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            board_tree(source, tree, str(uuid4()), full_stock=stock, firmware_banks=True, boot_cpu_only=True)
            for node in OUTPUTS:
                self.assertEqual(text(tree, node, "status"), "disabled")
            tee = "/reserved-memory/optee@68400000"
            subprocess.run(["fdtput", "-c", tree, tee], check=True)
            subprocess.run(["fdtput", "-tx", tree, tee, "reg", "68400000", "1000000"], check=True)
            subprocess.run(["fdtput", tree, tee, "no-map"], check=True)
            enable_panel(tree, build)
            self.assertEqual(source.read_bytes(), original)
            self.assertNotIn(b"mmc@1021c000", subprocess.check_output(["fdtget", "-l", tree, "/"]).split())
            self.assertEqual(text(tree, "/mmc@10214000", "status"), "okay")
            active = tree.read_bytes()
            for node, key, kind, value in (
                    ("/panel", "status", "s", "disabled"),
                    ("/gpu@10090000", "status", "s", "okay"),
                    ("/reserved-memory/boot-logo@9dc00000", "reg", "u", "0"),
                    ("/vop@1010e000", "iommus", "u", "0"),
                    ("/lvds/ports/port@1/endpoint", "remote-endpoint", "u", "0"),
                    ("/phy@20038000", "clocks", "u", "0"),
                    ("/regulator-panel", "enable-active-high", "u", "1"),
                    ("/panel/panel-timing", "clock-frequency", "u", "42000000")):
                tree.write_bytes(active)
                subprocess.run(["fdtput", "-t", kind, tree, node, key, value], check=True)
                with self.subTest(node=node), self.assertRaises(ValueError):
                    check_panel(tree)
