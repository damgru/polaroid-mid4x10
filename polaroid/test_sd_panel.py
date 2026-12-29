"""Guard the opt-in display variant of the Android SD handoff."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from sd_boot import board_tree
from sd_panel import OUTPUTS, check_android_panel, check_drm, check_panel, enable_panel, text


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
        for fault in (b"Division by zero in kernel.", b"1010e300.iommu: Error during raw reset", b"Disable stall request timed out",
                      b"Failed to attached device 1010e000.vop to IOMMU_mapping"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check_drm(b"\n".join(lines + [fault]))

    def test_panel_permissions(self):
        board = Path(__file__).parent / "android/mid4x10"
        panel = "/devices/platform/backlight/backlight/backlight"
        entries = [line.split() for line in (board / "ueventd.rc").read_text().splitlines()
                   if "backlight" in line]
        self.assertEqual(entries, [["/sys" + panel, name, "0644", "system", "system"]
                                   for name in ("bl_power", "brightness")])
        labels = (board / "sepolicy/vendor/genfs_contexts").read_text().splitlines()
        for name, kind in (("scale", "info"), ("max_brightness", "info"),
                           ("bl_power", "power"), ("brightness", "level")):
            self.assertIn(f"genfscon sysfs {panel}/{name} u:object_r:vendor_mid4x10_panel_{kind}:s0", labels)

    def test_android_panel(self):
        from test_graphics_boot import LOG

        drm = b"""2007c000.gpio: probed
1010e000.vop: Adding to iommu group 0
rockchip-drm display-subsystem: bound 1010e000.vop (ops)
rockchip-drm display-subsystem: bound lvds (ops)
[drm] Initialized rockchip 1.0.0 for display-subsystem on minor 0"""
        log = LOG.replace(LOG.splitlines()[1], drm) + (
            b"servicemanager: Caller(pid=380,uid=1000,sid=u:r:surfaceflinger:s0) Found "
            b"android.hardware.graphics.composer3.IComposer/default in device VINTF manifest.\n"
            b"MID4X10-panel-start\n/sys/class/drm/card0-LVDS-1\n"
            b"I/drmhwc  (  370): Attaching pipeline 'LVDS-1' to the display #0 (Primary)\n"
            b"Display 0 (HWC display 0): no display identification data\nDisplay 0\n"
            b"    connectionType=Internal\n    powerMode=On\n"
            b"    activeMode={id=0, hwcId=2, resolution=1024x600, vsyncRate=55.80 Hz, dpi=159}\n"
            b"MID4X10-panel-end\n")
        check_android_panel(log.replace(b"\n", b"\r\n"))
        info = (b"I/drmhwc  (  370): Backlight /sys/class/backlight/backlight/ "
                b"(powered=yes max=255 hw encoding)\n"
                b"I/drmhwc  (  370): Associated backlight backlight with display 0\n")
        lit = log.replace(b"Display 0 (", info + b"Display 0 (")
        check_android_panel(lit, backlight=True)
        event = b"[  265.542675] libprocessgroup: Created cgroup /sys/fs/cgroup/system/uid_1000/pid_474"
        mixed = lit.replace(b"with display 0\n", b"with display 0" + event + b"\r\n\r\n")
        check_android_panel(mixed, backlight=True)
        for bad in (mixed.replace(b"\r\n\r\n", b"\r\n"), mixed.replace(event, event + b" truncated"),
                    mixed.replace(b"370): Associated", b"371): Associated"),
                    mixed.replace(b"with display 0", b"with display 1"),
                    log, lit.replace(b"max=255", b"max=1"), lit.replace(b"370): Associated", b"371): Associated"),
                    lit + b' avc: denied { read } name="bl_power" scontext=u:r:hal_graphics_composer_default:s0',
                    lit + b" permissive=1", lit.replace(b"with display 0", b"with display 1")):
            with self.assertRaises(ValueError):
                check_android_panel(bad, backlight=True)
        for old, new in ((b"Display 0\n", b"Display 1\n"), (b"1024x600", b"1024x768"),
                         (b"55.80", b"60.00"), (b"Internal", b"External"), (b"On", b"Off"),
                         (b"  370)", b"  380)"), (b"card0", b"card1"), (b"pid=380", b"pid=381"),
                         (b"panel-end", b"timeout"), (b"panel-start", b"panel-end")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_android_panel(log.replace(old, new))
        for error in (b"headless mode", b"vblank wait timed out", b"DRM/KMS master access required",
                      b"init: Service 'vendor.hwcomposer-3' (pid 370) exited"):
            with self.subTest(error=error), self.assertRaises(ValueError):
                check_android_panel(log + error)

    @unittest.skipUnless(os.getenv("LVDS_GUEST_LOG"), "needs the private DW LVDS console")
    def test_private_android_panel(self):
        check_android_panel(Path(os.environ["LVDS_GUEST_LOG"]).read_bytes())

    @unittest.skipUnless(os.getenv("LVDS_BACKLIGHT_LOG"), "needs the private PWM guest console")
    def test_private_backlight(self):
        check_android_panel(Path(os.environ["LVDS_BACKLIGHT_LOG"]).read_bytes(), backlight=True)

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
                    ("/backlight", "default-brightness-level", "u", "255"),
                    ("/backlight", "num-interpolated-steps", "u", "1"),
                    ("/panel", "data-mirror", "u", "0"),
                    ("/panel/panel-timing", "interlaced", "u", "0"),
                    ("/panel/panel-timing", "doubleclk", "u", "0"),
                    ("/panel/panel-timing", "doublescan", "u", "0"),
                    ("/panel/panel-timing", "hsync-len", "u", "9"),
                    ("/panel/panel-timing", "vsync-len", "u", "3"),
                    ("/panel/panel-timing", "de-active", "u", "1"),
                    ("/panel/panel-timing", "hsync-active", "u", "1"),
                    ("/panel/panel-timing", "vsync-active", "u", "1"),
                    ("/panel/panel-timing", "pixelclk-active", "u", "1"),
                    ("/panel/panel-timing", "clock-frequency", "u", "42000000")):
                tree.write_bytes(active)
                subprocess.run(["fdtput", "-t", kind, tree, node, key, value], check=True)
                with self.subTest(node=node, key=key), self.assertRaises(ValueError):
                    check_panel(tree)
            # A shifted image can retain exactly the same clock, size and refresh rate.
            for axis, front, back in (("h", 19, 99), ("v", 7, 7)):
                tree.write_bytes(active)
                for side, value in (("front", front), ("back", back)):
                    subprocess.run(["fdtput", "-tu", tree, "/panel/panel-timing",
                                    axis + side + "-porch", str(value)], check=True)
                with self.subTest(axis=axis), self.assertRaisesRegex(ValueError, "panel mode"):
                    check_panel(tree)
