"""Check which pinned SD-stage payloads are and are not directly connected."""
import os
from pathlib import Path
import struct
import tempfile
import unittest

from check_miniloader import flash_sections
from check_rkbin import audit, pinned
from check_mini_storage import replay as replay_mini, replay_stored
from check_sd_selector import checked_loader
from check_stock import BLOCK, require
from recover_boot_regions import SLOT, STARTS
from stock_relocation import PARAMS
from sd_idblock import SIZE, build, verify


@unittest.skipUnless(all(os.getenv(name) for name in
                         ("RKDEV_SRC", "MINI_LOADER", "RKBIN_INPUTS", "RK_SD_DIAGNOSTIC")),
                     "needs pinned Rockchip inputs and read-only SD diagnostic image")
class SdChainInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rkdev = Path(os.environ["RKDEV_SRC"])
        cls.package_path = Path(os.environ["MINI_LOADER"])
        cls.inputs = Path(os.environ["RKBIN_INPUTS"])
        cls.card_path = Path(os.environ["RK_SD_DIAGNOSTIC"])
        # The host merger is the verified bridge between rkbin source inputs
        # and the packaged FlashData/FlashBoot sections in MINI_LOADER.
        audit(cls.inputs, cls.package_path)

    @unittest.skipUnless(os.getenv("SD_DTB"), "needs the Linux SD tree")
    def test_sd_payload_chain_through_ddr_and_miniloader(self):
        expected = build(self.rkdev, self.package_path)
        self.assertEqual(len(expected), SIZE)
        require(self.card_path.is_file() and not self.card_path.is_symlink() and
                self.card_path.stat().st_size in (4 << 30, 8 << 30) and
                self.card_path.stat().st_mode & 0o222 == 0,
                "expected read-only 4 or 8 GiB diagnostic SD image")
        if self.card_path.stat().st_size == 8 << 30:
            from fit_sd_image import inspect
            inspect(self.card_path, 8 << 21)
        with self.card_path.open("rb") as card:
            card.seek(64 * BLOCK)
            stored = card.read(SIZE)
        verify(stored)
        self.assertEqual(stored, expected)

        # DDR 2.03 is run from its pinned source. Its simulation replaces
        # training/controller outcomes and ends at the published bank record.
        from test_ddr_entry import DdrEntry
        result, _clocks, _delays, _writes, _serial, bank_record = DdrEntry().replay(0)
        self.assertEqual(result, 0)
        self.assertEqual(bank_record, struct.pack("<IIQQ", 1, 0, 0x60000000, 1 << 30))

        # MiniLoader starts after the ROM/DDR placement boundary: it is loaded
        # in DRAM by the harness. From there it selects SD, tolerates eMMC
        # timeout, retries three bad U-Boot copies and reaches the fourth.
        observed = []

        def at_reset(cpu, code):
            from unicorn.arm_const import UC_ARM_REG_CPSR
            observed.append((bytes(code), cpu.reg_read(UC_ARM_REG_CPSR) & 0xff,
                             bytes(cpu.mem_read(PARAMS, len(bank_record)))))

        with self.card_path.open("rb") as card:
            card.seek(64 * BLOCK)
            record = card.read(4 * BLOCK)
            self.assertEqual(record, stored[:4 * BLOCK])
            replay_mini(self.inputs, record, card=card, stored=True, failed=3,
                        transfer=True, emmc_fault="response", on_reset=at_reset, ddr_record=bank_record)
            card.seek(STARTS[0] * BLOCK)
            partition = card.read(4 * SLOT)
        self.assertEqual(len(observed), 1)
        payload, state, handoff = observed[0]
        self.assertEqual((payload, state, handoff), (checked_loader(partition), 0xd3, bank_record))

        # Reuse the two captured inputs across the separate U-Boot relocation model.
        from check_fdt_relocation import relocate
        from check_radio import cells
        tree = Path(os.environ["SD_DTB"]).read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            dtb = Path(tmp) / "handoff.dtb"
            _, _, result = relocate(payload, tree, prepare=lambda _: tree, ddr_record=handoff)
            dtb.write_bytes(result)
            self.assertEqual(cells(dtb, "/memory@60000000", "reg"), (0x60000000, 1 << 30))
        wrong = handoff[:-1] + bytes([handoff[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, "DDR record disagrees"):
            relocate(payload, tree, prepare=lambda _: tree, ddr_record=wrong)

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "needs verified local U-Boot")
    def test_final_card_retry_callbacks(self):
        from check_sd_selector import load
        loader = load(Path(os.environ["SD_SELECTOR"]))
        stages = []
        with self.card_path.open("rb") as card:
            actual = replay_stored(card, self.inputs, loader,
                                   on_reset=lambda cpu, code: stages.append(("normal", code)),
                                   on_fallback=lambda cpu, code: stages.append(("fallback", code)))
        self.assertTrue(actual == loader)
        self.assertTrue(stages == [("normal", loader), ("fallback", loader)])

    def test_reject_short_bank_record(self):
        from check_mini_storage import startup
        with self.assertRaisesRegex(ValueError, "DDR bank record length"):
            startup(self.inputs, ddr_record=bytes(23))

    def test_runtime_image_needs_verified_merger_mapping(self):
        """Raw file inequality is expected; audit above confirms the bridge."""
        _flashdata, idblock_flashboot = flash_sections(self.package_path.read_bytes())
        runtime_image = pinned(self.inputs, "rk312xminiloaderall.bin")
        self.assertEqual(len(idblock_flashboot), 63488)
        self.assertEqual(len(runtime_image), 62588)
        self.assertNotEqual(idblock_flashboot, runtime_image)
