"""Protect external-only storage routing and GPT first-stage discovery."""
import errno
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from check_radio import cells
from check_sd_routing import SD, SDIO, check_console, check_map, check_routing
from check_stock import BOOT, PAGE
from ram import sd_card, system_disk
from recover_boot_regions import rockchip_crc
from sd_boot import board_tree, mismatched_card, sd_bootconfig, parameter_slots, stock_layout, verify_full_ram, verify_parameters
from test_recover_boot_regions import layout
from test_ram_abi import files


class SdCardTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("SD_DTB"), "requires board SD DTB")
    def test_reject_uart_conflicts(self):
        source = Path(os.environ["SD_DTB"])
        groups = cells(source, SD, "pinctrl-0")
        uart, = cells(source, "/pinctrl/uart2/uart2-xfer", "phandle")
        bus = "/pinctrl/sdmmc/sdmmc-bus4"
        pins = cells(source, bus, "rockchip,pins")
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            for node, key, values in ((SD, "pinctrl-0", (*groups[:-1], uart)),
                                      (bus, "rockchip,pins", (*pins[:2], 2, *pins[3:])),
                                      (SD, "bus-width", (1,))):
                tree.write_bytes(source.read_bytes())
                subprocess.run(["fdtput", "-tu", tree, node, key, *map(str, values)], check=True)
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "SD pin"):
                    check_routing(tree)
            for key, value in (("stdout-path", "serial2"), ("linux,stdout-path", "serial2"),
                               ("bootargs", "console=ttyGS0 console=ttyS2"),
                               ("bootargs", "console=ttyGS0 earlycon")):
                tree.write_bytes(source.read_bytes())
                subprocess.run(["fdtput", "-ts", tree, "/chosen", key, value], check=True)
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "board console"):
                    check_console(tree)

    @unittest.skipUnless(os.getenv("SD_DTB"), "requires board SD DTB")
    def test_card_detect(self):
        source = Path(os.environ["SD_DTB"])
        bank = "/pinctrl/gpio@20084000"
        if b"cd-gpios" not in subprocess.check_output(["fdtget", "-p", source, SD]).split():
            with self.assertRaisesRegex(ValueError, "SD detect GPIO"):
                check_routing(source, require_cd_gpio=True)
            return
        gpio, = cells(source, bank, "phandle")
        none, = cells(source, "/pinctrl/pcfg-pull-none", "phandle")
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            for change in (("-tu", tree, SD, "cd-gpios", str(gpio), "3", "0"),
                           ("-tu", tree, SD, "cd-gpios", str(gpio), "4", "1"),
                           ("-tu", tree, SD, "cd-debounce-delay-ms", "0"),
                           ("-d", tree, SD, "cd-gpios"),
                           (tree, SD, "cd-inverted"), (tree, SD, "broken-cd"),
                           (tree, SD, "vmmc-supply"),
                           (tree, "/pinctrl/pcfg-pull-default", "bias-disable"),
                           ("-tu", tree, "/pinctrl/sdmmc/sdmmc-det", "rockchip,pins",
                            "1", "17", "1", str(none))):
                with self.subTest(change=change):
                    shutil.copyfile(source, tree)
                    subprocess.run(["fdtput", *change], check=True)
                    with self.assertRaisesRegex(ValueError, "SD"):
                        check_routing(tree)

    def test_root_register_windows(self):
        names = [SD, SDIO, "/other"]
        rows = [f"{0x10214000} 16384", f"{0x10218000} 16384"]
        check_map(names, rows + [f"{0x10210000} 16384 {0x10220000} 16384"])
        for bad in (f"{0x1021c000} 16384", f"0 4 {0x1021ffff} 4",
                    f"{0x10213fff} 2", f"{0x10218000} 4", "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_map(names, rows + [bad])
        with self.assertRaises(ValueError):
            check_map(names[:2], rows[::-1])

    @unittest.skipUnless(os.getenv("SD_DTB"), "requires SD DTB")
    def test_sd_controller_mutations(self):
        source = Path(os.environ["SD_DTB"])
        with tempfile.TemporaryDirectory() as tmp:
            tree, out = Path(tmp) / "in.dtb", Path(tmp) / "out.dtb"
            for change in (("-tx", tree, SD, "reg", "1021c000", "4000"),
                           ("-tx", tree, SD, "interrupts", "0", "10", "4"),
                           ("-tx", tree, SD, "clocks", "1", "1cb"),
                           ("-tx", tree, SD, "resets", "1", "53"),
                           ("-tx", tree, SD, "dmas", "1", "c"),
                           ("-d", tree, SD, "no-mmc"),
                           ("-d", tree, SD, "no-sdio"),
                           (tree, SD, "no-sd"),
                           ("-ptx", tree, "/other@1021c000", "reg", "1021c000", "4000")):
                with self.subTest(change=change):
                    shutil.copyfile(source, tree)
                    subprocess.run(["fdtput", *change], check=True)
                    with self.assertRaisesRegex(ValueError, "SD"):
                        board_tree(tree, out, str(uuid4()))

    def test_bootconfig_footer(self):
        uid = str(uuid4())
        for size in (1, PAGE - 1, PAGE, PAGE + 3):
            payload = b"x" * size
            result = sd_bootconfig(payload, uid)
            wrong, correct = mismatched_card(result)
            self.assertEqual(correct, uid)
            self.assertEqual(len(wrong), len(result))
            self.assertNotIn(uid.encode(), wrong)
            self.assertEqual(mismatched_card(wrong)[0], result)
            self.assertEqual(len(result) % PAGE, 0)
            length, checksum, magic = struct.unpack("<II12s", result[-20:])
            self.assertEqual(magic, b"#BOOTCONFIG\n")
            data = result[-20-length:-20]
            self.assertEqual(sum(data), checksum)
            self.assertEqual(data.rstrip(b"\0").decode().splitlines(),
                             ['androidboot.hardware = "mid4x10"', f'androidboot.boot_part_uuid = "{uid}"'])
            self.assertEqual(result[:-20-length].rstrip(b"\0"), payload)
        with self.assertRaises(ValueError):
            sd_bootconfig(b"x", uid + "\nandroidboot.hardware=other")

    def test_shell_probe_matches_identity_and_completion(self):
        name = "mid4x10-accounting"
        start = (b"SVC_EXEC service 'exec 5 (/system/bin/mid4x10-accounting)' pid 123 "
                 b"(uid 2000 gid 2000+0 context u:r:shell:s0) started\n")
        end = (b"Service 'exec 5 (/system/bin/mid4x10-accounting)' (pid 123) "
               b"exited with status 0 waiting\n")
        system_disk.verify_shell_probe(start + end, name)
        for log in (end + start, start + end.replace(b"123", b"124"),
                    start + end.replace(b"exec 5", b"exec 6"),
                    start + end.replace(b"status 0", b"status 37"),
                    start.replace(b"uid 2000", b"uid 0") + end,
                    start.replace(b"shell", b"init") + end,
                    (start + end).replace(name.encode(), b"sqlite/lock-test")):
            with self.subTest(log=log), self.assertRaises(ValueError):
                system_disk.verify_shell_probe(log, name)

    def test_full_ram_log_checks(self):
        log = (b"OF: reserved mem: 0x7dc00000..0x7fbfffff (32768 KiB) nomap non-reusable boot-logo@7dc00000\n"
               b"Memory: 958960K/1048576K available (61524K reserved, 24576K cma-reserved, 204800K highmem)\n")
        verify_full_ram(log)
        for key in (b"nomap", b"non-reusable", b"1048576K", b"204800K", b"0x7dc00000"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_full_ram(log.replace(key, b"0K"))

    @unittest.skipUnless(os.getenv("SD_DTB") and os.getenv("STOCK_DTB"), "requires SD and stock DTBs")
    def test_full_ram_and_smp(self):
        stock, source = (Path(os.environ[name]) for name in ("STOCK_DTB", "SD_DTB"))
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree.dtb"
            altered = Path(tmp) / "wrong.dtb"
            identity = str(uuid4())
            _, args = board_tree(source, tree, identity, full_stock=stock)
            self.assertIn("maxcpus=4", args.split())
            self.assertIn("mem=1024M", args.split())
            _, split = board_tree(source, tree, identity, full_stock=stock, firmware_banks=True)
            self.assertEqual(split.split(), [word for word in args.split() if word != "mem=1024M"])
            self.assertEqual(cells(tree, "/memory@60000000", "reg"), (0x60000000, 1 << 30))
            node = "/reserved-memory/boot-logo@9dc00000"
            self.assertEqual(cells(tree, node, "reg"), (0x9dc00000, 32 << 20))
            self.assertIn(b"no-map", subprocess.check_output(["fdtget", "-p", tree, node]).split())
            self.assertEqual(cells(source, "/memory@60000000", "reg"), (0x60000000, 512 << 20))
            for node in ("/cpus/cpu@f03", "/sram@10080000/smp-sram@0", "/memory@60000000"):
                shutil.copyfile(source, altered)
                subprocess.run(["fdtput", "-t", "u", altered, node, "reg", "0"], check=True)
                with self.subTest(node=node), self.assertRaises(ValueError):
                    board_tree(altered, tree, identity, full_stock=stock)

    @unittest.skipUnless(os.getenv("SD_DTB") and os.getenv("STOCK_DTB"), "requires SD and stock DTBs")
    def test_boot_cpu_only(self):
        stock, source = (Path(os.environ[name]) for name in ("STOCK_DTB", "SD_DTB"))
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree.dtb"
            for full, banks in ((None, False), (stock, False), (stock, True)):
                with self.subTest(full=bool(full), banks=banks):
                    _, args = board_tree(source, tree, str(uuid4()), full_stock=full,
                                         firmware_banks=banks, boot_cpu_only=True)
                    self.assertEqual([x for x in args.split() if x.startswith(("maxcpus=", "nr_cpus="))],
                                     ["maxcpus=0", "nr_cpus=1"])
                    self.assertEqual(subprocess.check_output(["fdtget", "-l", tree, "/cpus"]).split(),
                                     [b"cpu@f00"])
                    self.assertEqual(cells(tree, "/cpus/cpu@f00", "reg"), (0xf00,))
                    self.assertNotIn(b"enable-method", subprocess.check_output(
                        ["fdtget", "-p", tree, "/cpus"]).split())
                    self.assertNotIn(b"arm-pmu", subprocess.check_output(["fdtget", "-l", tree, "/"]).split())
            self.assertEqual(cells(source, "/cpus/cpu@f03", "reg"), (0xf03,))

    def test_parameter_validation(self):
        def record(data):
            return (struct.pack("<4sI", b"PARM", len(data)) + data +
                    struct.pack("<I", rockchip_crc(data))).ljust(4096, b"\0")

        valid = record(layout())
        for bad in (valid[:-1], valid[:8] + b"!" + valid[9:],
                    record(layout().replace(b"@0x14000(boot)", b"@0x14001(boot)"))):
            with self.assertRaises(ValueError):
                stock_layout(bad)
        with tempfile.TemporaryFile() as disk:
            for offset in parameter_slots():
                disk.seek(offset)
                disk.write(valid)
            self.assertEqual(len(parameter_slots()), 8)
            self.assertEqual(verify_parameters(disk, valid), sd_card.Layout(
                44 << 20, BOOT, 300 << 20, 2 << 30, 2412 << 20))
            disk.seek(parameter_slots()[-1])
            disk.write(b"!")
            with self.assertRaisesRegex(ValueError, "readback"):
                verify_parameters(disk, valid)
            disk.seek(64 * sd_card.SECTOR)
            disk.write(b"!")
            with self.assertRaisesRegex(ValueError, "loader"):
                verify_parameters(disk, valid)

    @unittest.skipUnless(shutil.which("sfdisk"), "requires sfdisk")
    def test_sparse_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(b"test" * 1024)
            with self.assertRaisesRegex(ValueError, "overlapping"):
                sd_card.make_card(tmp, source, layout=sd_card.Layout(
                    44 << 20, BOOT, 300 << 20, 2 << 30, 2300 << 20))
            card, _ = sd_card.make_card(tmp, source, layout=sd_card.Layout(
                44 << 20, BOOT, 300 << 20, 2 << 30, 2412 << 20))
            self.assertEqual(card.stat().st_size, 4 << 30)
            with card.open("rb") as disk:
                disk.seek(300 << 20)
                self.assertEqual(disk.read(4096), source.read_bytes())
            with self.assertRaisesRegex(ValueError, "length"):
                sd_card.verify_writes(card, source)

    @unittest.skipUnless(shutil.which("sfdisk"), "requires sfdisk")
    def test_large_data_is_sparse_and_size_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(bytes(4096))
            for bad in (31 << 20, (32 << 20) + 1, 4097 << 20):
                with self.assertRaisesRegex(ValueError, "whole MiB"):
                    sd_card.make_card(tmp, source, data_size=bad)
            card, _ = sd_card.make_card(tmp, source, data_size=4 << 30)
            self.assertEqual(card.stat().st_size, 8 << 30)
            self.assertLess(card.stat().st_blocks * 512, 512 << 20)
            with self.assertRaisesRegex(ValueError, "Unexpected data partition"):
                sd_card.verify_writes(card, card)
            with self.assertRaisesRegex(ValueError, "did not persist"):
                sd_card.verify_writes(card, card, data_size=4 << 30, readback=True)

    @unittest.skipUnless(hasattr(os, "SEEK_DATA"), "requires sparse seek")
    def test_sparse_slice_and_unsupported_filesystem(self):
        for unsupported in (False, True):
            with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as dest:
                source.write(b"unused")
                source.seek(2 * sd_card.MIB)
                source.write(b"marker")
                end = 4 * sd_card.MIB
                source.truncate(end)
                source.seek(6)
                expected = source.read()
                source.seek(6)
                dest.write(b"start")
                dest.truncate(5 + len(expected))
                seek = source.seek

                def checked_seek(offset, whence=0):
                    if unsupported and whence == os.SEEK_DATA:
                        raise OSError(errno.EINVAL, "unsupported")
                    return seek(offset, whence)

                with patch.object(source, "seek", checked_seek):
                    sd_card.copy_sparse(source, dest, len(expected))
                self.assertEqual(source.tell(), end)
                self.assertEqual(dest.tell(), 5 + len(expected))
                dest.seek(0)
                self.assertEqual(dest.read(), b"start" + expected)

    def test_sparse_copy_preserves_offsets_and_rejects_truncation(self):
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as dest:
            pattern = bytes(sd_card.MIB) + b"middle" + bytes(2 * sd_card.MIB)
            source.write(pattern)
            source.seek(0)
            dest.write(b"prefix")
            dest.truncate(6 + len(pattern))
            sd_card.copy_sparse(source, dest, len(pattern))
            self.assertEqual(dest.tell(), 6 + len(pattern))
            dest.seek(0)
            self.assertEqual(dest.read(), b"prefix" + pattern)
            with self.assertRaisesRegex(ValueError, "Short image"):
                sd_card.copy_sparse(source, dest, 1)

    def test_fuse_requires_shell_client_and_both_successful_exits(self):
        log = (b"SVC_EXEC service 'exec 3 (/system/bin/mid4x10-fuse-client)' pid 70 "
               b"(uid 2000 gid 2000+0 context u:r:shell:s0) started; waiting...\n"
               b"Service 'exec 3 (/system/bin/mid4x10-fuse-client)' (pid 70) exited with status 0 waiting\n"
               b"Service 'mid4x10-fuse' (pid 68) exited with status 0 oneshot\n")
        system_disk.verify_fuse(log)
        with self.assertRaisesRegex(ValueError, "quota"):
            system_disk.verify_fuse(log, quota=True)
        quota = b"Service 'exec 4 (/system/bin/mid4x10-quota-test)' (pid 71) exited with status 0 waiting"
        system_disk.verify_fuse(log + quota, quota=True)
        for bad in (log.replace(b"uid 2000", b"uid 0"), log.replace(b"shell:s0", b"init:s0"),
                    log.replace(b"0 oneshot", b"1 oneshot"), log.replace(b"0 waiting", b"1 waiting")):
            with self.assertRaises(ValueError):
                system_disk.verify_fuse(bad)

    def test_requires_named_partition_and_read_only_mount(self):
        parts = dict(files(system_disk.first_stage(b"init", sd=True)))
        self.assertNotIn("fstab.virt", parts)
        self.assertEqual(parts["fstab.mid4x10"].split(),
                         [b"/dev/block/by-name/system", b"/system", b"ext4", b"ro,noatime,noload",
                          b"wait,first_stage_mount", b"/dev/block/by-name/mid4x10-data",
                          b"/data", b"ext4", b"noatime,nosuid,nodev", b"wait,latemount,quota"])
        with self.assertRaisesRegex(ValueError, "GPT SD"):
            system_disk.verify(b"mmcblk0: p1 p2 p3\n/dev/block/vda", sd=True)

    def test_metadata_label_requires_exact_readback(self):
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run"), patch("subprocess.check_output") as read:
            for value in (b"", b"u:object_r:unlabeled:s0\0", b"u:object_r:metadata_file:s0"):
                read.return_value = value
                with self.assertRaisesRegex(ValueError, "metadata root"):
                    sd_card._label_metadata_root(Path(tmp) / "meta.raw")
                (Path(tmp) / "label").unlink()

    @unittest.skipUnless(shutil.which("sfdisk") and shutil.which("debugfs"), "requires sfdisk and debugfs")
    def test_external_metadata(self):
        parts = dict(files(system_disk.first_stage(b"init", sd=True, metadata=True)))
        self.assertIn(b"/dev/block/by-name/mid4x10-meta /metadata ext4 noatime,nosuid,nodev wait,first_stage_mount\n",
                      parts["fstab.mid4x10"])
        self.assertEqual(parts["fstab.mid4x10"], sd_card.PRODUCT_FSTAB)
        with self.assertRaises(ValueError):
            system_disk.first_stage(b"init", metadata=True)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(bytes(4096))
            card, _ = sd_card.make_card(tmp, source, metadata=True)
            parts = json.loads(subprocess.check_output(["sfdisk", "--json", card]))["partitiontable"]["partitions"]
            self.assertEqual([p["name"] for p in parts], ["boot", "system", "mid4x10-data", "mid4x10-meta"])
            data, meta = parts[2:]
            self.assertEqual(meta["start"], data["start"] + data["size"])
            self.assertEqual(meta["size"] * 512, 64 << 20)
            with card.open("rb") as stream:
                stream.seek(meta["start"] * 512 + 1024)
                superblock = stream.read(1024)
            self.assertEqual(superblock[56:58], b"\x53\xef")
            self.assertEqual(superblock[120:136].rstrip(b"\0"), b"mid4x10-meta")
            raw = Path(tmp) / "metadata.ext4"
            with card.open("rb") as stream, raw.open("xb") as dest:
                stream.seek(meta["start"] * 512)
                dest.truncate(meta["size"] * 512)
                sd_card.copy_sparse(stream, dest, meta["size"] * 512)
            label = subprocess.check_output(["debugfs", "-R", "ea_get -f /dev/stdout <2> security.selinux", raw],
                                            stderr=subprocess.PIPE)
            self.assertEqual(label, b"u:object_r:metadata_file:s0\0")

    @unittest.skipUnless(shutil.which("sfdisk"), "requires sfdisk")
    def test_geometry_and_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(b"test" * 1024**2)
            card, identity = sd_card.make_card(tmp, source)
            self.assertTrue(UUID(identity).int)
            capacity = card.stat().st_size
            self.assertEqual(capacity & (capacity - 1), 0)
            self.assertLessEqual(sd_card.BOOT_START + BOOT, sd_card.SYSTEM_START)
            with card.open("rb") as stream:
                stream.seek(sd_card.BOOT_START)
                self.assertEqual(stream.read(8), bytes(8))
                stream.seek(sd_card.SYSTEM_START)
                self.assertEqual(stream.read(source.stat().st_size), source.read_bytes())
                # ext4 s_feature_ro_compat on the default fresh data volume.
                stream.seek(sd_card.SYSTEM_START + source.stat().st_size + 1024 + 0x64)
                flags, = struct.unpack("<I", stream.read(4))
                self.assertEqual(flags & 0xa100, 0xa100)  # QUOTA | PROJECT | VERITY
            with self.assertRaises(FileExistsError):
                sd_card.make_card(tmp, source)

    @unittest.skipUnless(shutil.which("sfdisk"), "requires sfdisk")
    def test_rejects_missing_marker_and_writes_outside_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(bytes(4096))
            card, _ = sd_card.make_card(tmp, source)
            with self.assertRaisesRegex(ValueError, "did not persist"):
                sd_card.verify_writes(card, card)
            guest = Path(tmp) / "guest.raw"
            shutil.copyfile(card, guest)
            with guest.open("r+b") as stream:
                stream.seek(-1, 2)
                stream.write(b"X")
            with self.assertRaisesRegex(ValueError, "beyond data"):
                sd_card.verify_writes(card, guest)
            with guest.open("r+b") as stream:
                stream.seek(sd_card.SYSTEM_START)
                stream.write(b"X")
            with self.assertRaisesRegex(ValueError, "modified"):
                sd_card.verify_writes(card, guest)

    def test_no_host_devices_or_indirect_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            source.write_bytes(bytes(4096))
            alias = Path(tmp) / "sd.raw"
            alias.symlink_to(source)
            for path in (alias, Path("/dev/null"), Path(tmp)):
                with self.assertRaises(ValueError):
                    sd_card.make_card(tmp, path)
            with self.assertRaises(FileExistsError):
                sd_card.make_card(tmp, source)
            self.assertEqual(source.read_bytes(), bytes(4096))

    @unittest.skipUnless(os.getenv("SD_DTB") and os.getenv("STOCK_DTB"), "requires SD and stock DTBs")
    def test_physical_pinmux(self):
        stock, tree = (Path(os.environ[name]) for name in ("STOCK_DTB", "SD_DTB"))
        old, new = "/rksdmmc@10214000", "/mmc@10214000"
        self.assertEqual(cells(stock, old, "reg"), cells(tree, new, "reg"))
        self.assertEqual(cells(stock, "/rksdmmc@10218000", "reg"), cells(tree, SDIO, "reg"))
        self.assertEqual(cells(stock, "/rksdmmc@1021c000", "reg"), (0x1021c000, 0x4000))
        for a, b in (("bus-width", "bus-width"), ("fifo-depth", "fifo-depth"),
                     ("interrupts", "interrupts"), ("clock-frequency", "max-frequency"),
                     ("card-detect-delay", "card-detect-delay")):
            self.assertEqual(cells(stock, old, a), cells(tree, new, b))
        props = subprocess.check_output(["fdtget", "-p", tree, new]).split()
        for prop in (b"no-mmc", b"no-sdio", b"no-1-8-v"):
            self.assertIn(prop, props)
        groups = [("clk", "clk"), ("cmd", "cmd"), ("dectn", "det"), ("bus-width4", "bus4")]
        for (a, b), left, right in zip(groups, cells(stock, old, "pinctrl-0"),
                                      cells(tree, new, "pinctrl-0"), strict=True):
            vendor = "/pinctrl@20008000/gpio1_sdmmc0/sdmmc0-" + a
            mainline = "/pinctrl/sdmmc/sdmmc-" + b
            self.assertEqual(cells(stock, vendor, "phandle"), (left,))
            self.assertEqual(cells(tree, mainline, "phandle"), (right,))
            pins = cells(tree, mainline, "rockchip,pins")
            packed = tuple(bank << 12 | (10 + pin // 8) << 8 | (pin % 8) << 4 | mux
                           for bank, pin, mux in zip(pins[::4], pins[1::4], pins[2::4], strict=True))
            self.assertEqual(cells(stock, vendor, "rockchip,pins"), packed)
        with tempfile.TemporaryDirectory() as tmp:
            identity = str(uuid4())
            _, args = board_tree(tree, Path(tmp) / "tested.dtb", identity)
            self.assertIn("androidboot.boot_part_uuid=" + identity, args.split())
            self.assertNotIn("ttyS2", args)
