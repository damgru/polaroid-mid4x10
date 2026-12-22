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

    def test_panic_override(self):
        line = "console=ttyGS0 rdinit=/init mem=512M storagemedia=sd"
        probe_sd.check_wait_args(line)
        for option in ("panic=10", "panic=-1", "panic=0 panic=10", '"panic=1"'):
            with self.assertRaises(ValueError):
                probe_sd.check_wait_args(line + " " + option)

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
