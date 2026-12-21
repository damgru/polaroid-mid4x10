"""One ordered virtual monitor boot, including dynamic shared memory."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).parent / "ram"), *sys.path]):
    from rockchip_monitor import verify


LOG = b"""OPTEE UID CAPS SHM PASS
Memory: 987100K/1048576K available
optee: revision 4.9
optee: dynamic shared memory is enabled
optee: initialized driver
early mounts ready
Bionic ARM32: OP-TEE client GP TZ REG_MEM and device.pta session verified
ARM32 KeyMintTa SOFTWARE information verified
ARM32 KeyMintTa shared state survived last session close
ARM32 kmr-wire: four shared memory cases verified
ARM32 kmr-hal earlyBootEnded retained after reconnect
Android child exited cleanly
requesting reboot
reboot: Restarting system
"""


class MonitorTest(unittest.TestCase):
    @patch("ram.rockchip_boot.subprocess.check_output")
    def test_gic_alias_only_for_dw_guest(self, nm):
        nm.return_value = "68400000 00000008 T boot_primary_init_intc\n"
        from ram.rockchip_boot import SOURCE, check_virtual_gic
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            plat = work / "src/core/arch/arm/plat-mid4x10"
            plat.mkdir(parents=True)
            header = plat / "platform_config.h"
            header.write_bytes((SOURCE / "virt.h").read_bytes())
            check_virtual_gic(work)
            check_virtual_gic(work, dw_alias=True)
            header.write_bytes((SOURCE / "platform_config.h").read_bytes())
            (work / "out/core").mkdir(parents=True)
            config = work / "out/conf.mk"
            settings = ("PLATFORM=mid4x10\nPLATFORM_FLAVOR=virtrkgic\nCFG_PL011=y\n"
                        "CFG_TEE_CORE_NB_CORE=1\nCFG_TZDRAM_START=0x68400000\n")
            config.write_text(settings)
            pager = work / "out/core/tee-pager_v2.bin"
            words = bytes.fromhex("00901310 00a01310")
            pager.write_bytes(words)
            check_virtual_gic(work, dw_alias=True)
            with self.assertRaisesRegex(ValueError, "virtual GIC"):
                check_virtual_gic(work)
            for before, after in (("virtrkgic", "offline"), ("PL011=y", "PL011=n"),
                                  ("0x68400000", "0xb0000000"), ("CORE=1", "CORE=2")):
                config.write_text(settings.replace(before, after))
                with self.assertRaisesRegex(ValueError, "alias build"):
                    check_virtual_gic(work, dw_alias=True)
            config.write_text(settings)
            good = nm.return_value
            for bad in ("", nm.return_value * 2, nm.return_value.replace("68400000", "683ffffc"),
                        nm.return_value.replace("00000008", "00000010")):
                nm.return_value = bad
                with self.assertRaises(ValueError):
                    check_virtual_gic(work, dw_alias=True)
            nm.return_value = good
            for partial in (words[:4] * 2 + words, words[4:] * 2 + words):
                pager.write_bytes(partial)
                with self.assertRaisesRegex(ValueError, "linked RK GIC"):
                    check_virtual_gic(work, dw_alias=True)

    def test_split_rejects_dual_cpu_before_launch(self):
        from ram.secure_guest import boot
        with self.assertRaisesRegex(ValueError, "single CPU"):
            boot(Path("."), None, None, None, "", dual=True, rng=True, split_monitor=True)

    @unittest.skipUnless(os.getenv("TEE_SPLIT_LOGS"), "requires private full product logs")
    def test_full_product(self):
        from ram.rockchip_boot import verify_handoff
        from tee_image import verify as verify_product
        logs = Path(os.environ["TEE_SPLIT_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        secure = (logs / "secure.log").read_bytes()
        verify_handoff(normal, split=True)
        verify_product(normal, secure)
        with self.assertRaises(ValueError):
            verify_handoff(normal.replace(b"483fffff", b"48400fff"), split=True)
        with self.assertRaises(ValueError):
            verify_product(normal, secure.replace(b"KeyMint accepted MODULE_HASH", b"missing"))

    def test_rkram_layout(self):
        from ram.rockchip_boot import memory_base
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "out").mkdir()
            conf = work / "out/conf.mk"
            raw = ("CFG_TZDRAM_START=0x68400000\nCFG_TZDRAM_SIZE=0xe00000\n"
                   "CFG_SHMEM_START=0x69200000\nCFG_SHMEM_SIZE=0x200000\n")
            conf.write_text(raw)
            self.assertEqual(memory_base(work), 0x60000000)
            for bad in (raw.replace("6920", "4920"), raw.replace("6840", "6841"),
                        raw.replace("0xe00000", "0xf00000")):
                conf.write_text(bad)
                with self.assertRaisesRegex(ValueError, "layout"):
                    memory_base(work)

    @unittest.skipUnless(os.getenv("TEE_RKRAM_LOGS"), "requires private RK RAM product logs")
    def test_rkram_product(self):
        from ram.rockchip_boot import verify_handoff
        from tee_image import verify as verify_product
        logs = Path(os.environ["TEE_RKRAM_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        verify_handoff(normal, split=True, ram_base=0x60000000)
        verify_product(normal, (logs / "secure.log").read_bytes())
        with self.assertRaisesRegex(ValueError, "banks"):
            verify_handoff(normal, split=True)

    def test_build_id_optional(self):
        verify(LOG)
        verify(LOG.replace(b"4.9", b"4.9 (12345678)"))
        verify(LOG.replace(b"4.9\n", b"4.9\r\n"))

    def test_keystore_requires_a_separate_android_boot(self):
        with self.assertRaises(ValueError):
            verify(LOG, keystore=True)

    @unittest.skipUnless(os.getenv("TEE_MONITOR_LOG"), "requires a private split SD log")
    @patch.object(sys, "path", [str(Path(__file__).parent / "ram"), *sys.path])
    def test_sd_boot(self):
        log = Path(os.environ["TEE_MONITOR_LOG"]).read_bytes()
        verify(log, split=True, keystore=True)
        for marker in (b"started service 'keystore2' has pid", b"u:r:dumpstate:s0",
                       b"IKeystoreService/default", b"received SIGTERM", b"reboot: Restarting system"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                verify(log.replace(marker, b"missing"), split=True, keystore=True)

    def test_split_banks(self):
        banks = (b"node   0: [mem 0x0000000040000000-0x00000000483fffff]\r\n"
                 b"node   0: [mem 0x0000000049400000-0x000000007fffffff]\r\n")
        log = LOG.replace(b"Memory:", banks + b"Memory:").replace(b"1048576K", b"1032192K")
        verify(log, split=True)
        rk = log.replace(b"40000000-", b"60000000-").replace(b"483fffff", b"683fffff")
        rk = rk.replace(b"49400000", b"69400000").replace(b"7fffffff", b"9fffffff")
        verify(rk, split=True, ram_base=0x60000000)
        for bad in (log, rk.replace(b"683fffff", b"68400fff"), rk.replace(b"69400000", b"693ff000")):
            with self.assertRaisesRegex(ValueError, "banks"):
                verify(bad, split=True, ram_base=0x60000000)
        for bad in (LOG, log.replace(banks, b""), log.replace(banks, banks * 2),
                    log.replace(b"483fffff", b"48400fff"), log.replace(b"49400000", b"493ff000"),
                    log.replace(b"1032192K", b"1048576K")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(bad, split=True)

    def test_reject_incomplete_or_failed_sessions(self):
        for line in LOG.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                verify(LOG.replace(line, b""))
        state = b"ARM32 KeyMintTa shared state survived last session close\n"
        for bad in (LOG + LOG, LOG + b"OPTEE FAIL", LOG + b"Kernel panic",
                    LOG.replace(b"4.9", b"4.90"), LOG.replace(state, b"") + state,
                    LOG + b"Android child failed"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(bad)
