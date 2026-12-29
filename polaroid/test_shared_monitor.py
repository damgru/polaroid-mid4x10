"""Shared OP-TEE monitor transfer and handoff guards."""
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import Mock, call, patch

import qemu_early
import shared_monitor


class SharedMonitorTransferTest(unittest.TestCase):
    def test_transfer_writes_1024_byte_chunks_then_compares(self):
        address = 0x62000000
        data = bytes((i % 251 for i in range(2050)))
        with patch.object(shared_monitor, "request", return_value=b"OK") as request, \
             patch.object(shared_monitor, "compare") as compare:
            shared_monitor.transfer("socket", address, data)

        chunks = [data[offset:offset + 1024] for offset in range(0, len(data), 1024)]
        self.assertEqual(request.call_args_list, [
            call("socket", f"M{address + offset:x},{len(block):x}:{block.hex()}")
            for offset, block in zip(range(0, len(data), 1024), chunks)
        ])
        compare.assert_called_once_with("socket", address, data)

    def test_transfer_rejects_missing_write_ack(self):
        with patch.object(shared_monitor, "request", return_value=b"FAIL") as request, \
             patch.object(shared_monitor, "compare") as compare:
            with self.assertRaisesRegex(ValueError, "QEMU rejected loader memory"):
                shared_monitor.transfer("socket", 0x1000, b"payload")

        request.assert_called_once()
        compare.assert_not_called()

    def test_reject_second_secure_start_or_panic(self):
        log = Mock()
        guest = shared_monitor.Guest(None, None, None, log, ())
        boot = b"Primary CPU switching to normal world boot"
        for data in (b"", boot + boot, boot + b"Panic"):
            log.read_bytes.return_value = data
            with self.assertRaisesRegex(ValueError, "one clean"):
                guest.verify()

    def test_wrong_blx_target(self):
        jump = shared_monitor.INPUTS
        frame = [*jump[:3], *([0] * 12), jump[3] - 4]
        frame[6] = jump[4] + 4
        packet = struct.pack("<16I", *frame).hex().encode()
        with patch("qemu_handoff.request", side_effect=[b"OK", b"T05", packet]):
            with self.assertRaisesRegex(ValueError, "wrong bootrk BLX target"):
                shared_monitor.observe_linux(None, jump, blx=True)

    def test_stored_loader_requires_guarded_android_slot(self):
        for options in ({}, {"selector_record": True},
                        {"selector_record": True, "stock_slot": ("a", "b", "c"), "loader_args": "stock"}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "stored U-Boot"):
                qemu_early.early(Path("unused"), store_uboot=Path("unused"), **options)

    def test_mismatch_stops_before_vm_launch(self):
        with patch.object(shared_monitor, "load", return_value=b"reference"), \
                patch.object(shared_monitor, "command") as command:
            with self.assertRaisesRegex(ValueError, "MiniLoader payload differs"):
                with shared_monitor.start(None, None, None, None, None, trace_rng=False, sd_payload=b"other"):
                    self.fail("unexpected guest")
            command.assert_not_called()

    def test_dual_needs_dw_lvds_and_matching_boot_profile(self):
        for bad in (dict(boot_cpu_only=True), dict(qemu_quad=True), dict(dw_lvds=False)):
            options = dict(dw_monitor_qemu=Path("unused"), qemu_dual=True, dw_lvds=True)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "dual DW"):
                qemu_early.early(Path("unused"), **(options | bad))
        with self.assertRaisesRegex(ValueError, "shared dual"):
            with shared_monitor.start(None, None, None, None, None, trace_rng=False, dual=True):
                self.fail("unexpected guest")

    def test_quad_dw_profile_guards(self):
        for bad in (dict(boot_cpu_only=True), dict(dw_lvds=False)):
            options = dict(dw_monitor_qemu=Path("unused"), qemu_quad=True, dw_lvds=True)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "quad DW"):
                qemu_early.early(Path("unused"), **(options | bad))
        for bad in (dict(dual=True), dict(single_bank=False), dict(lvds=False),
                    dict(sd_payload=None), dict(dw_qemu=None)):
            options = dict(quad=True, single_bank=True, lvds=True, sd_payload=b"test", dw_qemu=Path("unused"))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                with shared_monitor.start(None, None, None, None, None, trace_rng=False, **(options | bad)):
                    self.fail("unexpected guest")

    @unittest.skipUnless(os.getenv("DW_QUAD_LOGS"), "needs the shared four-core DW consoles")
    def test_quad_dw_handoff(self):
        self.check_dw_handoff(Path(os.environ["DW_QUAD_LOGS"]), quad=True)

    def test_single_bank_arguments(self):
        for options in ({}, {"selector_record": True}, {"store_uboot": Path("unused")},
                        {"trust_gap": True, "selector_record": True, "store_uboot": Path("unused")}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "single bank"):
                qemu_early.early(Path("unused"), single_bank=True, **options)
        with self.assertRaisesRegex(ValueError, "SD ID block requires"):
            qemu_early.early(Path("unused"), sd_idblock=("a", "b"))

    @unittest.skipUnless(os.getenv("SINGLE_BANK_LOGS"), "needs one-bank Android and secure console logs")
    def test_single_bank_guest(self):
        from monitor_slot import verify_slot_boot
        from ram.rockchip_boot import verify_handoff

        folder = Path(os.environ["SINGLE_BANK_LOGS"])
        log = (folder / "normal.log").read_bytes()
        secure = (folder / "secure.log").read_bytes()
        options = dict(split=True, ram_base=0x60000000, logo=True)
        verify_handoff(log, **options, trust_nomap=True)
        verify_slot_boot(log, secure)
        for case in ("wrong-medium", "wrong-card", "short-data", "wrong-uuid"):
            with self.subTest(case=case):
                verify_handoff((folder / f"{case}.log").read_bytes(), **options, trust_nomap=True)
        self.assertEqual(secure.count(b"Primary CPU switching to normal world boot"), 1)
        with self.assertRaisesRegex(ValueError, "banks"):
            verify_handoff(log, **options)
        for marker in (b"optee@68400000", b"0x00000000693fffff", b"0x68400000..0x693fffff",
                       b"16384 KiB",
                       b"1048576K available", b"boot-logo@9dc00000"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                verify_handoff(log.replace(marker, b"wrong"), **options, trust_nomap=True)

    def test_dw_monitor_requires_guarded_boot(self):
        with self.assertRaisesRegex(ValueError, "DW monitor requires"):
            qemu_early.early(Path("unused"), dw_monitor_qemu=Path("unused"))

    def test_withheld_rng_is_opt_in(self):
        from ram.rockchip_boot import command
        for options in ({}, {"dw_monitor_qemu": Path("qemu"), "qemu_monitor_framework": True}):
            with self.assertRaisesRegex(ValueError, "withholding RNG"):
                qemu_early.early(Path("unused"), dw_withhold_rng=True, **options)
        with self.assertRaisesRegex(ValueError, "RNG control"):
            command(None, None, None, None, "", withhold_rng=True, trace_rng=True,
                    dw_qemu=Path("qemu"), stock_reset=Path("stock"))

    def test_withheld_rng_requires_ordered_timeout(self):
        trace = Mock()
        trace.exists.return_value = False
        events = [b"Loaded kernel module /lib/modules/virtio-rng.ko", b"init: Switching root",
                  b"init: ... started service 'prng_seeder' has pid 14",
                  b"prng_seeder: Hanging forever because setup failed: Timed out initializing conditioner"]
        log = b"\n".join(events)
        qemu_early.check_withheld_rng(log, trace)
        for bad in (log + events[-1], log.replace(events[0], b""), b"\n".join(reversed(events))):
            with self.assertRaises(ValueError):
                qemu_early.check_withheld_rng(bad, trace)
        trace.exists.return_value = True
        with self.assertRaisesRegex(ValueError, "unexpected virtual RNG trace"):
            qemu_early.check_withheld_rng(log, trace)

    @unittest.skipUnless(os.getenv("DW_CONTROL_LOGS"), "needs guest logs without virtio RNG device")
    def test_withheld_rng_guest(self):
        from monitor_slot import verify_slot_boot
        folder = Path(os.environ["DW_CONTROL_LOGS"])
        log = (folder / "normal.log").read_bytes()
        verify_slot_boot(log, (folder / "secure.log").read_bytes(), dw_card=True)
        qemu_early.check_withheld_rng(log, folder / "rng.trace")
        with self.assertRaisesRegex(ValueError, "prng_seeder failed"):
            qemu_early.check_vm_rng(log, builtin_rng=True)

    def test_monitor_jitter_exclusive(self):
        for other in ({"dw_monitor_qemu": None}, {"qemu_rng": Path("virt-rng")},
                      {"dw_withhold_rng": True}, {"dw_crypto_v1": Path("driver")},
                      {"qemu_monitor_framework": True}, {"qemu_h5_client": Path("client")}):
            options = {"dw_monitor_qemu": Path("qemu"), **other}
            with self.assertRaisesRegex(ValueError, "jitter requires"):
                qemu_early.early(Path("unused"), dw_jitter=Path("lib"), **options)

    def test_monitor_jitter_exchange(self):
        events = [b"init: Switching root", b"init: ... started service 'prng_seeder' has pid 22",
                  b"jent-init conditioned 192 bytes", b"jent-init client received 496 bytes and EOF",
                  b"jent-init reseeded after 256 requests",
                  b"jent-init completed 257 connections with 496 bytes and EOF each",
                  b"init: Service 'jitter_client' (pid 51) exited with status 0",
                  b"init: Service 'exec 5 (/system/bin/vdc keymaster earlyBootEnded)' (pid 74) exited with status 0",
                  b"init: ... started service 'surfaceflinger' has pid 89"]
        trace = Mock()
        trace.exists.return_value = False
        log = b"\n".join(events)
        qemu_early.check_monitor_jitter(log, trace)
        for event in events:
            with self.assertRaises(ValueError):
                qemu_early.check_monitor_jitter(log.replace(event, b""), trace)
        for bad in (log.replace(b"status 0", b"status 1"), log + events[4],
                    log.replace(events[4], b"") + events[4], log + b"virtio-rng",
                    log + b"rk_rng_guest.ko", log + b"Service 'keystore2' (pid 2) received SIGABRT"):
            with self.assertRaises(ValueError):
                qemu_early.check_monitor_jitter(bad, trace)
        trace.exists.return_value = True
        with self.assertRaises(ValueError):
            qemu_early.check_monitor_jitter(log, trace)

    @unittest.skipUnless(os.getenv("DW_JITTER_LOGS"), "needs the DW jitter monitor guest")
    def test_monitor_jitter_guest(self):
        from monitor_slot import verify_slot_boot
        from check_network_boot import check_network_boot
        folder = Path(os.environ["DW_JITTER_LOGS"])
        log = (folder / "normal.log").read_bytes()
        verify_slot_boot(log, (folder / "secure.log").read_bytes(), dw_card=True)
        check_network_boot(log)
        qemu_early.check_monitor_jitter(log, folder / "rng.trace")

    def test_crypto_provider_is_exclusive(self):
        for options in ({}, {"dw_monitor_qemu": Path("qemu"), "qemu_rng": Path("virt-rng")},
                        {"dw_monitor_qemu": Path("qemu"), "dw_withhold_rng": True}):
            with self.assertRaisesRegex(ValueError, "virtual Crypto v1"):
                qemu_early.early(Path("unused"), dw_crypto_v1=Path("driver"), **options)

    def test_crypto_reads_must_come_from_seeder(self):
        from ram.rng_fault import READ
        root = b"init: Switching root"
        start = b"init: ... started service 'prng_seeder' has pid 14"
        log = b"\n".join([b"Loaded kernel module /lib/modules/rk_rng_guest.ko", root,
                          start, READ, READ, READ, b"started service 'surfaceflinger' has pid 20"])
        qemu_early.check_crypto_rng(log)
        for bad in (log + READ, log.replace(READ, b"", 1), log.replace(READ, b"bad", 1) + READ,
                    log.replace(root, start), log + b"virtio-rng.ko", log + b"Timed out initializing conditioner",
                    log + b"Service 'prng_seeder' (pid 14) exited"):
            with self.assertRaises(ValueError):
                qemu_early.check_crypto_rng(bad)

    @unittest.skipUnless(os.getenv("DW_CRYPTO_LOGS"), "needs the shared Crypto v1 guest")
    def test_crypto_guest(self):
        from check_network_boot import check_network_boot
        from monitor_slot import verify_slot_boot
        folder = Path(os.environ["DW_CRYPTO_LOGS"])
        log = (folder / "normal.log").read_bytes()
        verify_slot_boot(log, (folder / "secure.log").read_bytes(), dw_card=True)
        qemu_early.check_crypto_rng(log)
        check_network_boot(log)
        with self.assertRaises(ValueError):
            qemu_early.check_vm_rng(log, builtin_rng=True)

    def test_dw_environment_is_private_to_guest(self):
        from ram.rockchip_boot import monitor_env
        with patch.dict(os.environ, MID4X10_EMPTY_SLOT="1", MID4X10_CARD="0", MID4X10_GIC_ALIAS="0",
                        MID4X10_LVDS="1", MID4X10_RNG="1", MID4X10_POWER_KEY="1"):
            env = monitor_env(Path("qemu"))
            self.assertEqual(env["MID4X10_CARD"], "1")
            self.assertEqual(env["MID4X10_GIC_ALIAS"], "1")
            self.assertNotIn("MID4X10_EMPTY_SLOT", env)
            self.assertNotIn("MID4X10_POWER_KEY", env)
            self.assertNotIn("MID4X10_POWER_KEY", monitor_env(None))
            self.assertNotIn("MID4X10_LVDS", env)
            self.assertEqual(monitor_env(Path("qemu"), lvds=True)["MID4X10_LVDS"], "1")
            self.assertNotIn("MID4X10_LVDS", monitor_env(None))
            self.assertNotIn("MID4X10_RNG", env)
            self.assertEqual(monitor_env(Path("qemu"), crypto=True)["MID4X10_RNG"], "1")
            for key in ("MID4X10_CARD", "MID4X10_EMPTY_SLOT", "MID4X10_GIC_ALIAS"):
                self.assertNotIn(key, monitor_env(None))
            self.assertEqual(os.environ["MID4X10_CARD"], "0")

    @unittest.skipUnless(os.getenv("DW_DUAL_LOGS"), "needs dual DW reset and SD guard logs")
    def test_dual_dw_handoff(self):
        self.check_dw_handoff(Path(os.environ["DW_DUAL_LOGS"]), quad=False)

    def check_dw_handoff(self, folder, *, quad):
        from monitor_slot import check_dual_monitor
        from ram.rockchip_boot import verify_handoff
        import sd_guard

        count = 4 if quad else 2
        for case in ("", "wrong-medium", "wrong-uuid", "wrong-card", "short-data"):
            with self.subTest(case=case or "accepted"):
                prefix = case + "-" if case else ""
                normal = (folder / (prefix + "guest.log")).read_bytes()
                secure = (folder / (prefix + "tee.log")).read_bytes()
                check_dual_monitor(normal, secure, quad=quad)
                with self.assertRaises(ValueError):
                    check_dual_monitor(normal, secure, quad=not quad)
                verify_handoff(normal, split=True, ram_base=0x60000000, logo=True, trust_nomap=True)
                args = normal.split(b"Kernel command line: ", 1)[1].splitlines()[0].split()
                self.assertEqual([x for x in args if x.startswith((b"maxcpus=", b"nr_cpus="))],
                                 [f"maxcpus={count}".encode(), f"nr_cpus={count}".encode()])
                sd_guard.verify(normal, accepted=not case, live=True, wrong_uuid=case == "wrong-uuid",
                                wrong_card=case in ("wrong-card", "short-data"))

    @unittest.skipUnless(os.getenv("DW_MONITOR_LOGS"), "needs DesignWare shared monitor guest logs")
    def test_dw_monitor_guest(self):
        from monitor_slot import verify_slot_boot
        from qemu_handoff import check_rng_transfer
        from ram.rockchip_boot import verify_handoff

        folder = Path(os.environ["DW_MONITOR_LOGS"])
        log = (folder / "normal.log").read_bytes()
        secure = (folder / "secure.log").read_bytes()
        verify_slot_boot(log, secure, dw_card=True)
        qemu_early.check_vm_rng(log, builtin_rng=True)
        check_rng_transfer((folder / "rng.trace").read_bytes())
        with self.assertRaises(ValueError):
            verify_slot_boot(log, secure)
        for name in ("normal", "wrong-medium", "wrong-card", "short-data", "wrong-uuid"):
            with self.subTest(name=name):
                verify_handoff((folder / f"{name}.log").read_bytes(), split=True,
                               ram_base=0x60000000, logo=True, trust_nomap=True)

    def test_same_monitor_requires_relocated_entry(self):
        with self.assertRaisesRegex(ValueError, "relocated-entry"):
            qemu_early.early(Path("unused"), same_monitor=True)


if __name__ == "__main__":
    unittest.main()
