"""Remote packet checks and opt-in real ARM decompression regressions."""
from contextlib import redirect_stdout
import io
import os
import struct
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from check_appended import check, handoff, symbols
from qemu_handoff import IMAGE, observe_monitor_entry, request, run, set_entry


class DebuggerTest(unittest.TestCase):
    def test_gic_alias_is_local_to_selected_board_run(self):
        class Probe(Exception):
            pass

        qemu = Path(__file__).resolve()
        jump = (0, 3066, 0x65600000, 0x6594eb34, 0x62000000)
        with patch.dict(os.environ, MID4X10_GIC_ALIAS="inherited", MID4X10_EMPTY_SLOT="1", MID4X10_LVDS="1",
                        MID4X10_STOCK_TIMING="1"), \
                patch("qemu_handoff.subprocess.Popen", side_effect=Probe) as start:
            for binary, enabled, slot in ((None, False, False), (qemu, False, False),
                                          (qemu, True, False), (qemu, True, True)):
                with self.assertRaises(Probe):
                    run(jump[-1], b"probe", jump[2], b"", b"", external_ramdisk=(0x65bf0000, b""),
                        loader_regs=jump, alias_qemu=binary, gic_alias=enabled, empty_slot=slot)
                self.assertNotIn("MID4X10_STOCK_TIMING", start.call_args.kwargs["env"])
                self.assertNotIn("MID4X10_LVDS", start.call_args.kwargs["env"])
                self.assertEqual(start.call_args.args[0][0], str(binary) if binary else "qemu-system-arm")
                self.assertEqual(start.call_args.kwargs["env"].get("MID4X10_GIC_ALIAS"),
                                 "1" if enabled else None)
                self.assertEqual(start.call_args.kwargs["env"].get("MID4X10_EMPTY_SLOT"),
                                 "1" if slot else None)
            with self.assertRaises(Probe):
                run(jump[-1], b"probe", jump[2], b"", b"", external_ramdisk=(0x65bf0000, b""),
                    loader_regs=jump, alias_qemu=qemu, gic_alias=True, diskless_board=True)
            self.assertEqual(start.call_args.kwargs["env"]["MID4X10_LVDS"], "1")
            self.assertNotIn("-drive", start.call_args.args[0])
            self.assertNotIn("MID4X10_CARD", start.call_args.kwargs["env"])
            self.assertNotIn("MID4X10_STOCK_TIMING", start.call_args.kwargs["env"])
            with self.assertRaisesRegex(ValueError, "stock timing requires"):
                run(0, b"", 0, b"", b"", stock_timing=True)
            with self.assertRaisesRegex(ValueError, "diskless board"):
                run(0, b"", 0, b"", b"", diskless_board=True, gic_alias=True, dw_card=qemu)
            with self.assertRaisesRegex(ValueError, "empty slot requires"):
                run(0, b"", 0, b"", b"", empty_slot=True)
            with self.assertRaisesRegex(ValueError, "alias requires"):
                run(0, b"", 0, b"", b"", alias_qemu=qemu, gic_alias=True)
            self.assertEqual(os.environ["MID4X10_GIC_ALIAS"], "inherited")

    def test_failed_observation_still_checks_stopped_overlay(self):
        jump = (0, 3066, 0x65600000, 0x6594eb34, 0x62000000)
        before = bytearray(64)
        struct.pack_into("<I", before, 60, jump[-1])
        entered = before.copy()
        set_entry(entered, jump[-1], jump[2], jump)
        stopped = entered.copy()
        struct.pack_into("<I", stopped, 60, IMAGE)
        for disk_failed in (False, True):
            with (tempfile.TemporaryDirectory() as tmp, patch("qemu_handoff.subprocess.run"),
                  patch("qemu_handoff.subprocess.Popen") as popen, patch("qemu_handoff.connect_debugger"),
                  patch("qemu_handoff.compare"), patch("qemu_handoff.request") as request,
                  redirect_stdout(io.StringIO())):
                card = Path(tmp) / "card"
                with card.open("wb") as disk:
                    disk.truncate(4 << 30)
                vm = popen.return_value.__enter__.return_value
                request.side_effect = [before.hex().encode(), before.hex().encode(), b"OK",
                                       entered.hex().encode(), b"OK", b"T05", stopped.hex().encode()]

                def inspect(directory):
                    vm.wait.assert_called_once_with(timeout=10)
                    self.assertTrue((directory / "sd.raw").samefile(card))
                    if disk_failed:
                        raise ValueError("DropBox crash")

                check = Mock(side_effect=inspect)
                with self.assertRaisesRegex(ValueError, "zygote exited") as caught:
                    run(jump[-1], b"", jump[2], b"", b"", loader_regs=jump,
                        external_ramdisk=(0x65bf0000, b""), dw_card=card,
                        alias_qemu=Path(__file__), gic_alias=True, after_snapshot=check,
                        after_image=Mock(side_effect=ValueError("zygote exited")))
                check.assert_called_once()
                self.assertEqual(str(caught.exception.__cause__), "DropBox crash" if disk_failed else "None")

    def test_snapshot_hardlink_across_tmpdir_filesystems(self):
        root = Path("/dev/shm")
        if not root.is_dir() or not os.access(root, os.W_OK) or root.stat().st_dev == Path("/tmp").stat().st_dev:
            self.skipTest("requires distinct writable /dev/shm and /tmp filesystems")
        jump = (0, 3066, 0x65600000, 0x6594eb34, 0x62000000)
        with tempfile.TemporaryDirectory(dir=root) as folder, patch.object(tempfile, "tempdir", "/tmp"):
            card = Path(folder) / "card"
            for dw in (False, True):
                with card.open("wb") as stream:
                    stream.truncate((4 << 30) if dw else (256 << 20))
                options = (dict(loader_regs=jump, external_ramdisk=(0x65bf0000, b""),
                                dw_card=card, alias_qemu=Path(__file__), gic_alias=True)
                           if dw else dict(synthetic_sd=card))

                def inspect(args, *, cwd, **kwargs):
                    self.assertTrue((Path(cwd) / "sd.raw").samefile(card))
                    self.assertEqual(Path(cwd).parent, card.parent)
                    self.assertTrue(any("snapshot=on,file=sd.raw" in arg for arg in args))
                    self.assertTrue(args[args.index("-gdb") + 1].startswith("unix:/tmp/"))
                    raise InterruptedError

                with self.subTest(dw=dw), patch("qemu_handoff.subprocess.Popen", side_effect=inspect):
                    with self.assertRaises(InterruptedError):
                        run(jump[-1], b"probe", jump[2], b"", b"", **options)
                    self.assertEqual(list(Path(folder).iterdir()), [card])
                    self.assertEqual(card.stat().st_nlink, 1)

    def test_dw_card_uses_a_private_snapshot(self):
        jump = (0, 3066, 0x65600000, 0x6594eb34, 0x62000000)
        with tempfile.TemporaryDirectory() as tmp, patch("qemu_handoff.subprocess.Popen",
                                                        side_effect=InterruptedError) as start:
            path = Path(tmp) / "card"
            path.touch()
            opts = dict(loader_regs=jump, external_ramdisk=(0x65bf0000, b""),
                        dw_card=path, alias_qemu=Path(__file__), gic_alias=True)
            with self.assertRaisesRegex(ValueError, "sector count"):
                run(jump[-1], b"", jump[2], b"", b"", **opts)
            with path.open("wb") as disk:
                disk.truncate(4 << 30)
            with self.assertRaisesRegex(ValueError, "sector count"):
                run(jump[-1], b"", jump[2], b"", b"", dw_data_mib=4096, **opts)
            start.assert_not_called()
            with self.assertRaisesRegex(ValueError, "free slot"):
                run(jump[-1], b"", jump[2], b"", b"", empty_slot=True, **opts)
            with self.assertRaises(InterruptedError):
                run(jump[-1], b"", jump[2], b"", b"", **opts)
            self.assertNotIn("MID4X10_STOCK_TIMING", start.call_args.kwargs["env"])
            with self.assertRaisesRegex(ValueError, "snapshot check requires"):
                run(0, b"", 0, b"", b"", after_snapshot=lambda _: None)
            with patch("qemu_handoff.subprocess.run") as create, self.assertRaises(InterruptedError):
                run(jump[-1], b"", jump[2], b"", b"", after_snapshot=lambda _: self.fail(), **opts)
            create.assert_called_once_with(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "raw",
                                            "-b", "sd.raw", "guest.qcow2"],
                                           cwd=start.call_args.kwargs["cwd"], check=True)
            self.assertIn("if=none,id=sys,format=qcow2,file=guest.qcow2", start.call_args.args[0])
            with self.assertRaisesRegex(ValueError, "stock timing requires"):
                run(jump[-1], b"", jump[2], b"", b"", stock_timing=True, **opts)
            with self.assertRaises(InterruptedError):
                run(jump[-1], b"", jump[2], b"", b"", lvds=True, stock_timing=True, **opts)
            self.assertEqual(start.call_args.kwargs["env"]["MID4X10_STOCK_TIMING"], "1")
            args = start.call_args.args[0]
            self.assertIn("if=none,id=sys,format=raw,snapshot=on,file=sd.raw", args)
            self.assertIn("sd-card,bus=mid-sd,drive=sys", args)
            self.assertNotIn("sdhci-pci,addr=01", args)
            self.assertEqual(start.call_args.kwargs["env"]["MID4X10_CARD"], "1")
            with self.assertRaisesRegex(ValueError, "DW DMA requires a card"):
                run(0, b"", 0, b"", b"", dw_dma=True)
            with self.assertRaises(InterruptedError):
                run(jump[-1], b"", jump[2], b"", b"", dw_dma=True, **opts)
            self.assertEqual(start.call_args.kwargs["env"]["MID4X10_CARD"], "dma")
            self.assertNotIn("MID4X10_STOCK_TIMING", start.call_args.kwargs["env"])
            with self.assertRaises(InterruptedError):
                run(jump[-1], b"", jump[2], b"", b"", lvds=True, **opts)
            self.assertEqual(start.call_args.kwargs["env"]["MID4X10_LVDS"], "1")
            with self.assertRaisesRegex(ValueError, "LVDS requires"):
                run(0, b"", 0, b"", b"", lvds=True)

    def test_relocated_entry_requires_the_checked_addresses(self):
        packet = bytearray(68)
        jump = (0, 3066, 0x65600000, 0x6594eb34, 0x62000000)
        set_entry(packet, jump[4], jump[2], jump)
        self.assertEqual(struct.unpack_from("<2I", packet, 56), jump[3:])
        for index in (2, 4):
            bad = list(jump)
            bad[index] += 4
            with self.assertRaisesRegex(ValueError, "loader registers"):
                set_entry(packet, bad[4], bad[2], tuple(bad))

    def test_stock_jump_registers(self):
        packet = bytearray(range(80))
        old = bytes(packet)
        jump = (0, 3066, 0x65600000, 0x60005b34, 0x62000000)
        set_entry(packet, jump[4], jump[2], jump)
        self.assertEqual(struct.unpack_from("<3I", packet), jump[:3])
        self.assertEqual(struct.unpack_from("<2I", packet, 56), jump[3:])
        self.assertEqual(packet[12:56], old[12:56])
        self.assertEqual(packet[64:], old[64:])
        for index in range(len(jump)):
            bad = list(jump)
            bad[index] ^= 4
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "loader registers"):
                set_entry(packet, jump[4], jump[2], tuple(bad))
        legacy = bytearray(old)
        set_entry(legacy, jump[4], jump[2], None)
        self.assertEqual(legacy, old[:8] + struct.pack("<I", jump[2]) + old[12:])

    @patch("qemu_handoff.connect_debugger")
    @patch("qemu_handoff.request")
    def test_monitor_observes_both_entries(self, rpc, connect):
        jump = (0, 3066, 0x65600000, 0x60005b34, 0x62000000)
        first = [*jump[:3], *([0] * 11), *jump[3:]]
        second = first[:14] + [0, IMAGE]
        for stage, index in [(0, 14), (0, 15), (0, 1), (1, 2), (1, 15), (None, None)]:
            with self.subTest(stage=stage, index=index):
                frames = [first.copy(), second.copy()]
                if stage is not None:
                    frames[stage][index] ^= 4
                replies = []
                for frame in frames:
                    replies.extend([b"OK", b"T05", struct.pack("<16I", *frame).hex().encode(), b"OK"])
                rpc.side_effect = replies + [b"OK"]
                if stage is not None:
                    with self.assertRaisesRegex(ValueError, "wrong"):
                        observe_monitor_entry(None, "unused", jump)
                else:
                    rpc.reset_mock()
                    observe_monitor_entry(None, "unused", jump)
                    self.assertEqual([call.args[1] for call in rpc.call_args_list],
                                     ["Z1,62000000,4", "c", "g", "z1,62000000,4",
                                      "Z1,60008000,4", "c", "g", "z1,60008000,4", "D"])

    def test_fragmented_reply(self):
        sock = Mock()
        sock.recv.side_effect = [b"+", b"$", b"O", b"K#", b"9", b"a"]
        self.assertEqual(request(sock, "g"), b"OK")
        self.assertEqual(sock.sendall.call_args_list[0].args, (b"$g#67",))
        sock.sendall.assert_called_with(b"+")

    def test_bad_reply(self):
        for parts in ([b"-"], [b"+", b"$", b"OK#00"], [b"+", b"$", b"OK#", b""]):
            sock = Mock()
            sock.recv.side_effect = parts
            with self.assertRaises(ValueError):
                request(sock, "g")


@unittest.skipUnless(os.getenv("APPENDED_QEMU_BUILD"), "requires appended ARM probe and QEMU")
class HandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["APPENDED_QEMU_BUILD"])
        cls.tree = (root / "rk3126-midb147pce51-probe.dtb").read_bytes()
        archive = (root / "usr/initramfs_inc_data").read_bytes()
        boot = root / "arch/arm/boot"
        cls.syms = symbols(boot / "compressed/vmlinux")
        cls.image = (boot / "Image").read_bytes()
        with redirect_stdout(io.StringIO()):
            cls.blob = check(root, archive, cls.tree)

    def test_both_paths(self):
        for entry in (0x60408000, 0x62000000):
            with self.subTest(entry=entry), redirect_stdout(io.StringIO()):
                r2 = handoff(entry, self.blob, self.syms, len(self.image))
                run(entry, self.blob, r2, self.image, self.tree)

    def test_reject_wrong_register_and_changed_bytes(self):
        entry = 0x60408000
        with redirect_stdout(io.StringIO()):
            r2 = handoff(entry, self.blob, self.syms, len(self.image))
        with self.assertRaisesRegex(ValueError, "unexpected handoff"):
            run(entry, self.blob, r2 + 8, self.image, self.tree)
        changed = bytes([self.image[0] ^ 1]) + self.image[1:]
        with self.assertRaisesRegex(ValueError, "memory differs"):
            run(entry, self.blob, r2, changed, self.tree)
        changed = self.tree[:-1] + bytes([self.tree[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, "memory differs"):
            run(entry, self.blob, r2, self.image, changed)
