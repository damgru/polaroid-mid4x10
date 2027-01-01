"""Private simulated board handoff and host-only refusal controls."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import probe_sd
from pack_probe import pack, wait_tree
from check_stock import BOOT, read_local
from ram.build import build


class WaitCardTest(unittest.TestCase):
    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "STOCK_DTB", "NETWORK_DTB")),
                         "needs matched U-Boot, stock DTB and network DTB")
    def test_power_selection(self):
        from stock_pmic import fallback
        selector = Path(os.environ["SD_SELECTOR"])
        stock = Path(os.environ["STOCK_DTB"]).read_bytes()
        network = Path(os.environ["NETWORK_DTB"]).read_bytes()
        # The stock tree enables RK818. Only that run should try address 0x1c.
        writes = fallback(selector, stock, stock=True)
        self.assertEqual(fallback(selector, network), writes)
        with self.assertRaisesRegex(ValueError, "unexpected PMIC probe path"):
            fallback(selector, stock)

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SNAPSHOT_BUILD", "STOCK_PARM",
                                                   "SD_RADIO_IMAGE", "SD_CAMERA_IMAGE")),
                         "needs diskless snapshot kernel and both packed diagnostics")
    def test_snapshot_profiles(self):
        for profile, other in (("radio", "camera"), ("camera", "radio")):
            inputs = tuple(Path(os.environ[k]) for k in
                           ("SD_SNAPSHOT_BUILD", f"SD_{profile.upper()}_IMAGE", "STOCK_PARM"))
            with self.subTest(profile=profile):
                probe_sd.validated_probe(*inputs, snapshot=profile)
                with self.assertRaisesRegex(ValueError, "expected standalone"):
                    probe_sd.validated_probe(*inputs, snapshot=other)

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SNAPSHOT_BUILD", "STOCK_PARM", "SD_IOMUX_IMAGE")),
                         "needs diskless snapshot kernel and packed IOMUX diagnostic")
    def test_iomux_snapshot_profile(self):
        root = Path(os.environ["SD_SNAPSHOT_BUILD"])
        parm = Path(os.environ["STOCK_PARM"])
        image = Path(os.environ["SD_IOMUX_IMAGE"])
        probe_sd.validated_probe(root, image, parm, snapshot="iomux")
        for other in ("radio", "camera"):
            with self.subTest(expected=other), self.assertRaises(ValueError):
                probe_sd.validated_probe(root, image, parm, snapshot=other)
            other_image = os.getenv(f"SD_{other.upper()}_IMAGE")
            if other_image:
                with self.subTest(actual=other), self.assertRaises(ValueError):
                    probe_sd.validated_probe(root, Path(other_image), parm, snapshot="iomux")

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SNAPSHOT_BUILD", "STOCK_PARM", "SD_IRQ_IMAGE")),
                         "needs diskless IRQ image")
    def test_irq_profile_isolated(self):
        root = Path(os.environ["SD_SNAPSHOT_BUILD"])
        parm = Path(os.environ["STOCK_PARM"])
        image = Path(os.environ["SD_IRQ_IMAGE"])
        probe_sd.validated_probe(root, image, parm, snapshot="irq")
        for other in ("radio", "camera", "iomux"):
            with self.subTest(expected=other), self.assertRaises(ValueError):
                probe_sd.validated_probe(root, image, parm, snapshot=other)
            other_image = os.getenv(f"SD_{other.upper()}_IMAGE")
            if other_image:
                with self.subTest(actual=other), self.assertRaises(ValueError):
                    probe_sd.validated_probe(root, Path(other_image), parm, snapshot="irq")

    def test_panic_override(self):
        line = "console=ttyGS0 rdinit=/init mem=512M storagemedia=sd"
        probe_sd.check_wait_args(line)
        for option in ("panic=10", "panic=-1", "panic=0 panic=10", '"panic=1"'):
            with self.assertRaises(ValueError):
                probe_sd.check_wait_args(line + " " + option)

    def test_checked_reference_before_reader(self):
        from check_sd_readback import verify
        record = b"P" * 4096
        payload = b"probe"
        boot = probe_sd.BOOT_LBA * probe_sd.BLOCK
        offsets = list(probe_sd.parameter_slots())
        self.assertEqual(len(offsets), 8)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.raw"
            with path.open("w+b") as disk:
                disk.truncate(boot + BOOT)
                for pos in offsets:
                    disk.seek(pos)
                    disk.write(record)
                disk.seek(boot)
                disk.write(payload)
                disk.flush()
                path.chmod(0o400)
                with patch("check_sd_readback.check_sectors"), patch("sd_idblock.verify"), \
                        patch("check_sd_readback.identity") as reader, \
                        patch.object(probe_sd, "checked_loader") as loader, \
                        patch("sd_boot.stock_layout", return_value=SimpleNamespace(boot=boot)), \
                        patch.object(probe_sd, "validated_probe",
                                     return_value=(None, payload, None, None, record)) as validate:
                    inputs = ("build", "image", "parm")
                    self.assertEqual(verify(path, None, probe=inputs, panel=True),
                                     (boot + BOOT) // probe_sd.BLOCK)
                    validate.assert_called_once_with(*inputs, panel=True, snapshot=None)
                    loader.assert_called_once_with(bytes(4 * probe_sd.SLOT))
                    verify(path, None, probe=inputs, zero_gaps=True)
                    gap = offsets[-1] + len(record)
                    disk.seek(gap)
                    disk.write(b"x")
                    disk.flush()
                    verify(path, None, probe=inputs)
                    with self.assertRaisesRegex(ValueError, f"LBA {gap // probe_sd.BLOCK}$"):
                        verify(path, "sdc", probe=inputs, zero_gaps=True)
                    reader.assert_not_called()
                    disk.seek(gap)
                    disk.write(bytes(1))
                    disk.flush()
                    loader.side_effect = ValueError("invalid U-Boot")
                    with self.assertRaisesRegex(ValueError, "invalid U-Boot"):
                        verify(path, "sdc", probe=inputs)
                    loader.side_effect = None
                    for pos in offsets + [boot, boot + BOOT - 1]:
                        with self.subTest(offset=pos):
                            disk.seek(pos)
                            old = disk.read(1)
                            disk.seek(pos)
                            disk.write(b"!")
                            disk.flush()
                            error = "parameter copy" if pos < boot else "boot slot"
                            with self.assertRaisesRegex(ValueError, error):
                                verify(path, "sdc", probe=inputs)
                            disk.seek(pos)
                            disk.write(old)
                            disk.flush()
                    validate.side_effect = ValueError("stale kernel")
                    with self.assertRaisesRegex(ValueError, "stale kernel"):
                        verify(path, "sdc", probe=inputs)
                    reader.assert_not_called()

    def test_refuse_existing_output_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "existing"
            existing.write_bytes(b"keep")
            link = root / "link"
            link.symlink_to(root / "absent")
            with patch.object(probe_sd, "assemble") as assemble:
                for path in (existing, link, probe_sd.ROOT / "probe.raw"):
                    with self.subTest(path=path), self.assertRaises(ValueError):
                        probe_sd.save(SimpleNamespace(output=path))
                assemble.assert_not_called()
            self.assertEqual(existing.read_bytes(), b"keep")

    def test_failed_simulation_leaves_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.raw"
            with self.assertRaisesRegex(ValueError, "sector count"):
                probe_sd.save(SimpleNamespace(output=path, sectors=31116289))
            self.assertEqual(list(path.parent.iterdir()), [])

    @unittest.skipUnless(os.getenv("PROBE_BUILD") and os.getenv("SD_WAIT_IMAGE"), "needs the private SD wait probe")
    def test_reject_automatic_reboot(self):
        root = Path(os.environ["PROBE_BUILD"])
        image = read_local(Path(os.environ["SD_WAIT_IMAGE"]), BOOT)
        tree = wait_tree(read_local(root / "rk3126-midb147pce51-probe.dtb", BOOT))
        kernel, resource = probe_sd.reproduce(image, BOOT, tree)
        self.assertEqual(probe_sd.unpack(image, tree), (kernel, build(sd_wait=True)))
        with self.assertRaisesRegex(ValueError, "no-reboot"):
            probe_sd.unpack(pack(kernel, build(), resource, BOOT), tree)
        with self.assertRaisesRegex(ValueError, "no-reboot"):
            probe_sd.unpack(pack(kernel, build(recovery_diagnostic=True), resource, BOOT), tree)

    @unittest.skipUnless(all(os.getenv(k) for k in ("PROBE_BUILD", "SD_WAIT_IMAGE", "SD_SELECTOR", "STOCK_PARM",
                         "RKDEV_SRC", "MINI_LOADER", "RKBIN_INPUTS", "SD_WAIT_QEMU")), "needs private SD fixtures")
    def test_simulated_card(self):
        self.simulated_card(False)

    @unittest.skipUnless(all(os.getenv(k) for k in ("WAIT_PANEL_BUILD", "WAIT_PANEL_IMAGE", "SD_SELECTOR",
                         "STOCK_PARM", "RKDEV_SRC", "MINI_LOADER", "RKBIN_INPUTS", "SD_WAIT_QEMU")),
                         "needs diskless panel kernel, packed probe and board QEMU")
    def test_simulated_panel(self):
        root = Path(os.environ["WAIT_PANEL_BUILD"])
        image = read_local(Path(os.environ["WAIT_PANEL_IMAGE"]), BOOT)
        tree = wait_tree(read_local(root / "rk3126-midb147pce51-wait.dtb", BOOT), panel_build=root)
        kernel, resource = probe_sd.reproduce(image, BOOT, tree)
        with self.assertRaisesRegex(ValueError, "no-reboot"):
            probe_sd.unpack(image, tree)
        with self.assertRaisesRegex(ValueError, "no-reboot"):
            probe_sd.unpack(pack(kernel, build(sd_wait=True), resource, BOOT), tree, panel=True)
        self.simulated_card(True, pmic_fallback=True)

    def simulated_card(self, panel, *, pmic_fallback=False):
        env = os.environ
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "probe.raw"
            probe_sd.save(SimpleNamespace(
                panel=panel, pmic_fallback=pmic_fallback, build=Path(env["WAIT_PANEL_BUILD" if panel else "PROBE_BUILD"]),
                probe=Path(env["WAIT_PANEL_IMAGE" if panel else "SD_WAIT_IMAGE"]), parm=Path(env["STOCK_PARM"]),
                selector=Path(env["SD_SELECTOR"]), inputs=Path(env["RKBIN_INPUTS"]), source=Path(env["RKDEV_SRC"]),
                package=Path(env["MINI_LOADER"]), alias_qemu=Path(env["SD_WAIT_QEMU"]),
                sectors=31116288, output=output))
            self.assertEqual(output.stat().st_size, 31116288 * 512)
            self.assertEqual(output.stat().st_mode & 0o777, 0o400)
            with output.open("rb") as stream:
                for sector in (0, 24608, 114688, 614400, 4939776):
                    stream.seek(sector * 512)
                    self.assertEqual(stream.read(512), bytes(512))
