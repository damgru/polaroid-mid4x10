"""Private ARM integration checks over a synthetic sparse SD file."""
import os
from pathlib import Path
import struct
import tempfile
import unittest

from check_sd_parm import selection
from check_sd_selector import headers, load
from check_stock import BLOCK, BOOT, PAGE
from loader_cmdline import android_record, command
from pack_probe import RESOURCE, pack
from qemu_stock_reset import run
from recover_boot_regions import FW_BASE
from stock_preboot import MISC, preboot
from stock_relocation import BOARD, DEST
from stock_slot_reads import BOOT_LBA, read_slot, start_bootrk


@unittest.skipUnless(all(os.getenv(k) for k in ("RKRAM_WORK", "SD_SELECTOR", "STOCK_PARM")),
                     "requires private virtual monitor, U-Boot and PARM")
class SlotReadTest(unittest.TestCase):
    def setUp(self):
        self.loader = Path(os.environ["SD_SELECTOR"])
        self.payload = load(self.loader)
        record = android_record(Path(os.environ["STOCK_PARM"]).read_bytes())
        self.line = command(record, original=False)
        self.kernel = b"K" * (PAGE + 1)
        self.ram = b"R" * 4095
        self.disk = tempfile.TemporaryFile()
        self.addCleanup(self.disk.close)
        self.disk.seek(FW_BASE * BLOCK)
        self.disk.write(record)
        self.disk.seek(BOOT_LBA * BLOCK)
        self.disk.write(pack(self.kernel, self.ram, b"resource", BOOT))

    def resource_slot(self, tree):
        header = struct.pack("<4s4x3BxI", b"RSCE", 1, 1, 1, 2).ljust(BLOCK, b"\0")
        second = RESOURCE["write_image"](header, [("rk-kernel.dtb", tree), ("logo.bmp", b"logo")])
        self.disk.seek(BOOT_LBA * BLOCK)
        self.disk.write(pack(self.kernel, self.ram, second, BOOT))

    def replay(self, resource=None, *, selector_record=False):
        vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
        read_slot(vm, self.payload, self.disk, self.line, (0x40000, 1), self.kernel, self.ram,
                  resource=resource, selector_record=selector_record)

    def test_stored_selector_reads_and_rejection(self):
        blank, update, boot = headers()
        self.disk.seek(FW_BASE * BLOCK)
        sectors = self.disk.read(128 * BLOCK)
        read = self.disk.read
        requests = []

        def observe(length):
            requests.append((self.disk.tell() // BLOCK, length // BLOCK))
            return read(length)

        self.disk.read = observe
        for record in (blank, update, boot[:BLOCK] + blank[BLOCK:], boot[:-1] + b"x"):
            self.disk.seek(64 * BLOCK)
            self.disk.write(record)
            requests.clear()
            with self.assertRaisesRegex(ValueError, "selector record"):
                selection(self.payload, sectors, stock=False, sd_disk=self.disk)
            self.assertEqual(requests, [(64, 4)])
        self.disk.seek(64 * BLOCK)
        self.disk.write(boot)
        requests.clear()
        self.assertEqual(selection(self.payload, sectors, stock=False, sd_disk=self.disk),
                         (self.line, (0x40000, 1)))
        self.assertEqual(requests, [(64, 4), (FW_BASE, 128)])
        requests.clear()
        self.replay(selector_record=True)
        self.assertEqual(requests, [(FW_BASE, 128), (64, 4), (FW_BASE, 128),
                                    (MISC, 3), (BOOT_LBA, 4), (BOOT_LBA + 32, 33), (BOOT_LBA + 96, 8)])
        self.disk.seek(64 * BLOCK)
        self.disk.write(update)
        with self.assertRaisesRegex(ValueError, "selector record"):
            self.replay(selector_record=True)

    def test_relocated_mmc_timeout_and_mux(self):
        self.disk.seek(64 * BLOCK)
        self.disk.write(headers()[2])
        self.disk.seek(FW_BASE * BLOCK)
        sectors = self.disk.read(128 * BLOCK)
        for fifo in (("empty", "stuck"), ("stuck", "reset")):
            with self.subTest(fifo=fifo):
                vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
                self.assertEqual(selection(self.payload, sectors, stock=False, sd_disk=self.disk,
                                           relocated_vm=vm, fifo=fifo), (self.line, (0x40000, 1)))
                # The storage model must release its pages before later callbacks.
                for base in (0x10214000, 0x1021c000):
                    self.assertFalse(any(lo <= base <= hi for lo, hi, _ in vm.mem_regions()))
                preboot(vm, self.disk)

        vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
        # Change only the relocated PC2/PC3 mux literal to UART2. The
        # simulated disk must never serve PARM with those pins stolen.
        mux = DEST + 0x1d84
        self.assertEqual(vm.mem_read(mux, 4), struct.pack("<I", 0x0fff0555))
        vm.mem_write(mux, struct.pack("<I", 0x0fff05a5))
        self.disk.seek(0)
        with self.assertRaisesRegex(ValueError, "storage pin selection"):
            selection(self.payload, sectors, stock=False, sd_disk=self.disk, relocated_vm=vm)
        self.assertEqual(self.disk.tell(), 68 * BLOCK)

    def test_invalid_capacity_before_identification(self):
        self.disk.seek(FW_BASE * BLOCK)
        sectors = self.disk.read(128 * BLOCK)
        for size in (FW_BASE * BLOCK, (4 << 30) + 1):
            with self.subTest(size=size):
                self.disk.truncate(size)
                self.disk.seek(0)
                with self.assertRaisesRegex(ValueError, "invalid SD capacity"):
                    selection(self.payload, sectors, stock=False, sd_disk=self.disk)
                self.assertEqual(self.disk.tell(), 0)

    def test_stored_parameter_window_must_match(self):
        self.disk.seek(64 * BLOCK)
        self.disk.write(headers()[2])
        self.disk.seek(FW_BASE * BLOCK)
        sectors = self.disk.read(128 * BLOCK)
        self.disk.seek(FW_BASE * BLOCK + 4096)
        self.disk.write(b"x")
        with self.assertRaisesRegex(ValueError, "parameter window changed"):
            selection(self.payload, sectors, stock=False, sd_disk=self.disk)

    def test_default_command_and_lmb_guards(self):
        for address, replacement, error in (
                (DEST + 0x3f745 + 8, b"other", "default boot command"),
                (DEST + 0x40525, b"misc", "bootrk defaults"),
                (BOARD + 0x4c, struct.pack("<I", 120 << 20), "memory reservations")):
            with self.subTest(error=error):
                vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
                vm.mem_write(address, replacement)
                with self.assertRaisesRegex(ValueError, error):
                    start_bootrk(vm)

    def test_sd_preboot_decisions(self):
        self.assertEqual(MISC, 24608)
        self.disk.seek(64 * BLOCK)
        self.disk.write(headers()[2])
        for command, options, expected in (
                (b"", dict(vbus=True), None),
                (b"", dict(reboot=0x5242c303), "0xba70"),
                (b"", dict(sample=1), "0xba70"),
                (b"", dict(sample=1, vbus=True), "0x19754"),
                (b"", dict(sample=175, vbus=True), "0xbab4"),
                (b"boot-recovery", {}, "0x18474"),
                (b"boot-factory", {}, "0x18474"),
                (b"bootloader", {}, "0xa4ac"),
                (b"loader", {}, "0xa4ac"),
                (b"other", {}, "blank diagnostic misc")):
            with self.subTest(command=command, options=options):
                self.disk.seek(MISC * BLOCK)
                self.disk.write(command.ljust(3 * BLOCK, b"\0"))
                vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
                self.disk.seek(FW_BASE * BLOCK)
                selection(self.payload, self.disk.read(128 * BLOCK), stock=False,
                          relocated_vm=vm, sd_disk=self.disk)
                if expected is None:
                    preboot(vm, self.disk, **options)
                else:
                    with self.assertRaisesRegex(ValueError, expected):
                        preboot(vm, self.disk, **options)

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB"),
                         "needs private recovery and matching board tree")
    def test_recovery_bcb_reads(self):
        from check_fdt_relocation import SOURCE
        from check_stock import RECOVERY, align, inspect, read_local
        from stock_slot_reads import RECOVERY_LBA

        tree = read_local(Path(os.environ["STOCK_DTB"]), 0x20000)
        data = read_local(Path(os.environ["STOCK_RECOVERY"]), RECOVERY)
        kernel, _, size, _ = inspect(data, RECOVERY, tree)
        offset = PAGE + align(len(kernel))
        ramdisk = data[offset:offset + size]
        self.assertEqual(RECOVERY_LBA, 114688)
        self.disk.seek(64 * BLOCK)
        self.disk.write(headers()[2])
        self.disk.seek(RECOVERY_LBA * BLOCK)
        self.disk.write(data)

        def replay_bcb(command):
            self.disk.seek(MISC * BLOCK)
            self.disk.write(command.ljust(3 * BLOCK, b"\0"))
            vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
            read_slot(vm, self.payload, self.disk, self.line, (0x40000, 1), kernel, ramdisk,
                      resource=(tree, SOURCE), selector_record=True, recovery=True)

        replay_bcb(b"boot-recovery")
        for command, error in ((b"", "expected recovery bootrk"), (b"other", "expected recovery bootrk"),
                               (b"boot-factory", "unexpected recovery BCB")):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, error):
                replay_bcb(command)
        for pos, error in ((PAGE, "payload differs"), (offset, "payload differs"),
                           (offset + align(size) + 3 * BLOCK, "tree differs")):
            with self.subTest(pos=pos):
                self.disk.seek(RECOVERY_LBA * BLOCK + pos)
                self.disk.write(bytes([data[pos] ^ 1]))
                with self.assertRaisesRegex(ValueError, error):
                    replay_bcb(b"boot-recovery")
                self.disk.seek(RECOVERY_LBA * BLOCK + pos)
                self.disk.write(data[pos:pos + 1])

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB"),
                         "needs private recovery and matching board tree")
    def test_recovery_kernel_handoff(self):
        self.recovery_handoff()

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB"),
                         "needs private recovery and matching board tree")
    def test_recovery_arm_decompression(self):
        self.decompress_recovery()

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB"),
                         "needs private recovery and matching board tree")
    def test_recovery_start_kernel(self):
        self.decompress_recovery(enter_linux=True)

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB"),
                         "needs private recovery and matching board tree")
    def test_recovery_machine_selection(self):
        self.decompress_recovery(scan_tree=True)

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB"),
                         "needs private recovery and matching board tree")
    def test_recovery_diagnostic_layout(self):
        from ram.build import build
        self.decompress_recovery(scan_tree=True, diagnostic=build(recovery_diagnostic=True))

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB") and
                         os.getenv("RECOVERY_IRQ_QEMU"), "requires private inputs and GIC alias QEMU")
    def test_recovery_irq_mapping(self):
        from ram.build import build
        diagnostic = build(recovery_diagnostic=True)
        for enabled in (False, True):
            with self.subTest(gic_alias=enabled):
                self.decompress_recovery(scan_tree=True, diagnostic=diagnostic, irq_alias=enabled)

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB") and
                         os.getenv("RECOVERY_IRQ_QEMU"), "requires private inputs and board QEMU")
    def test_recovery_clock_registration(self):
        from ram.build import build
        diagnostic = build(recovery_diagnostic=True)
        for enabled in (False, True):
            with self.subTest(board_registers=enabled):
                self.decompress_recovery(scan_tree=True, diagnostic=diagnostic, irq_alias=True,
                                         board_registers=enabled)

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB") and
                         os.getenv("RECOVERY_IRQ_QEMU"), "requires private inputs and board QEMU")
    def test_recovery_frame_and_rootfs(self):
        from ram.build import build
        diagnostic = build(recovery_diagnostic=True)
        for timing in (False, True):
            with self.subTest(stock_timing=timing):
                self.decompress_recovery(scan_tree=True, diagnostic=diagnostic, irq_alias=True,
                                         board_registers=True, timing=timing)

    @unittest.skipUnless(os.getenv("STOCK_RECOVERY") and os.getenv("STOCK_DTB") and
                         os.getenv("RECOVERY_SD_QEMU"), "requires private inputs and PL330 board QEMU")
    def test_recovery_sd_partition(self):
        from ram.build import build
        marker = b"MID4X10-SD-PID1-SECTOR-READ-V1"
        with tempfile.TemporaryDirectory() as tmp:
            card = Path(tmp) / "blank.raw"
            mbr = bytearray(512)
            struct.pack_into("<4xB3xII", mbr, 446, 0x83, 0x2340, 0x45ab)
            mbr[510:] = b"\x55\xaa"
            with card.open("xb") as disk:
                disk.write(mbr)
                disk.truncate(4 << 30)
            with self.assertRaisesRegex(ValueError, "requires recovery diagnostic"):
                build(recovery_sd=True)
            diagnostic = build(recovery_diagnostic=True, recovery_sd=True)
            for corrupt, mmc in ((False, False), (True, False), (False, True)):
                with self.subTest(corrupt=corrupt, mmc=mmc):
                    sector = bytearray(marker.ljust(BLOCK, b"\xa5"))
                    if corrupt:
                        sector[-1] ^= 1
                    with card.open("r+b") as disk:
                        disk.seek(0x2340 * BLOCK)
                        disk.write(sector)
                    self.decompress_recovery(scan_tree=True, diagnostic=diagnostic, irq_alias=True,
                                             board_registers=True, timing=True, card=card, corrupt=corrupt, mmc=mmc)
                    with card.open("rb") as disk:
                        self.assertEqual(disk.read(BLOCK), mbr)
                        disk.seek(0x2340 * BLOCK)
                        self.assertEqual(disk.read(BLOCK), sector)

    def decompress_recovery(self, *, enter_linux=False, scan_tree=False, diagnostic=None, irq_alias=None,
                            board_registers=None, timing=None, card=None, corrupt=False, mmc=False):
        import hashlib
        from qemu_handoff import run as decompress_arm
        from stock_kernel import decompress

        regs, kernel, tree, base, initrd, args = self.recovery_handoff(diagnostic)
        # Pin the executable wrapper as well as the embedded LZO stream.
        self.assertEqual(hashlib.sha256(kernel).hexdigest(),
                         "af01b047ac031c9144e2ec23b6f03ac6e8a6735eb007e3616dc6dbb17bacd283")
        raw = decompress(kernel)
        observe = None
        if enter_linux or scan_tree:
            from functools import partial
            from stock_kernel import kernel_symbols
            layout = (tree, base, len(initrd), args) if scan_tree else None
            observe = partial(self.observe_recovery_entry, symbols=dict(kernel_symbols(raw)), regs=regs,
                              layout=layout, irq_alias=irq_alias, board_registers=board_registers,
                              timing=timing, sd=card is not None, corrupt=corrupt, mmc=mmc)
        irq = {}
        if irq_alias is not None:
            binary = "RECOVERY_SD_QEMU" if card else "RECOVERY_IRQ_QEMU"
            irq = dict(alias_qemu=Path(os.environ[binary]), gic_alias=irq_alias, cpus=2,
                       dw_card=card, lvds=card is not None,
                       diskless_board=bool(board_registers) and card is None, stock_timing=bool(timing))
        decompress_arm(regs[4], kernel, regs[2], raw, tree, after_image=observe,
                       loader_regs=regs, external_ramdisk=(base, initrd), memory_mib=1536, **irq)

    def observe_recovery_entry(self, sock, *, symbols, regs, layout, irq_alias, board_registers, timing, sd, corrupt, mmc):
        from qemu_handoff import IMAGE, compare, request

        # The first stop is physical. The next two require working page tables.
        self.assertEqual(request(sock, f"z1,{IMAGE:x},4"), b"OK")
        phys_offset = IMAGE - symbols[b"stext"]

        def stop(pc, timeout=5):
            self.assertEqual(request(sock, f"Z1,{pc:x},4"), b"OK")
            self.assertTrue(request(sock, "c", interrupt_after=timeout).startswith((b"T05", b"S05")))
            registers = bytes.fromhex(request(sock, "g").decode())
            self.assertEqual(struct.unpack_from("<I", registers, 15 * 4)[0], pc)
            self.assertEqual(request(sock, f"z1,{pc:x},4"), b"OK")
            return struct.unpack_from("<I", registers)[0]

        stop(symbols[b"__turn_mmu_on"] + phys_offset)
        stop(symbols[b"__mmap_switched"])
        stop(symbols[b"start_kernel"])
        compare(sock, symbols[b"__machine_arch_type"], struct.pack("<I", regs[1]))
        compare(sock, symbols[b"__atags_pointer"], struct.pack("<I", regs[2]))
        midr = bytes.fromhex(request(sock, f"m{symbols[b'processor_id']:x},4").decode())
        # ARM implementer and Cortex-A7 part, independent of revision.
        self.assertEqual(struct.unpack("<I", midr)[0] & 0xff00fff0, 0x4100c070)

        if layout is None:
            return
        tree, base, size, args = layout
        stop(symbols[b"setup_arch"])
        stop(symbols[b"setup_processor"])
        self.assertEqual(stop(symbols[b"setup_machine_fdt"]), regs[2])
        stop(symbols[b"early_init_dt_scan_chosen"])
        stop(symbols[b"early_init_dt_scan_memory"])
        self.assertEqual(stop(symbols[b"arm_memblock_init"]), symbols[b"meminfo"])
        tree_va = regs[2] - phys_offset
        for key, value in ((b"machine_desc", symbols[b"__mach_desc_RK3126_DT"]),
                           (b"initial_boot_params", tree_va), (b"phys_initrd_start", base),
                           (b"phys_initrd_size", size), (b"__pv_phys_offset", 0x60000000)):
            compare(sock, symbols[key], struct.pack("<I", value))
        compare(sock, tree_va, tree)
        compare(sock, symbols[b"boot_command_line"], args + b"\0")
        # ARM 3.10 meminfo: count, then (physical base, size, highmem) per bank.
        compare(sock, symbols[b"meminfo"], struct.pack("<7I", 2, 0x60000000, 512 << 20, 0,
                                                       0x80000000, 512 << 20, 1))

        self.assertEqual(stop(symbols[b"paging_init"]), symbols[b"__mach_desc_RK3126_DT"])
        self.check_memblock(sock, symbols, phys_offset, regs[2], len(tree), base, size)

        if irq_alias is None:
            return

        stop(symbols[b"unflatten_device_tree"])
        stop(symbols[b"init_IRQ"])
        stop(symbols[b"irqchip_init"])
        self.assertEqual(stop(symbols[b"of_irq_init"]), symbols[b"__irqchip_begin"])
        stop(symbols[b"gic_of_init"])
        self.assertEqual(stop(symbols[b"gic_init_bases"]), 0)
        if not irq_alias:
            # The virt PCI aperture returns all ones for the absent GICD_TYPER.
            self.assertEqual(request(sock, "Qqemu.PhyMemMode:1"), b"OK")
            try:
                compare(sock, 0x10139004, b"\xff" * 4)
            finally:
                self.assertEqual(request(sock, "Qqemu.PhyMemMode:0"), b"OK")
            return
        self.assertEqual(stop(symbols[b"gic_dist_init"]), symbols[b"gic_data"])
        self.assertEqual(stop(symbols[b"gic_cpu_init"]), symbols[b"gic_data"])
        stop(symbols[b"time_init"])
        compare(sock, symbols[b"handle_arch_irq"], struct.pack("<I", symbols[b"gic_handle_irq"]))

        if board_registers is None:
            return
        stop(symbols[b"rk312x_dt_init_timer"])
        stop(symbols[b"of_clk_init"])
        stop(symbols[b"rk_clk_tree_init"])
        if not board_registers:
            self.assertEqual(stop(symbols[b"do_DataAbort"]), 0)
            # ARM do_DataAbort(addr, fsr, pt_regs). Check the failing
            # clock name and caller without assuming a slab address.
            context = struct.unpack_from("<3I", bytes.fromhex(request(sock, "g").decode()))[2]
            fault = struct.unpack("<17I", bytes.fromhex(request(sock, f"m{context:x},44").decode()))
            self.assertEqual(fault[1], 0)
            self.assertEqual(fault[14], symbols[b"__clk_init"] + 0x228)
            self.assertEqual(fault[15], symbols[b"strcmp"] + 4)
            compare(sock, fault[9], b"clk_nandc\0")
            return
        for name in (b"console_init", b"calibrate_delay", b"rest_init", b"kernel_init",
                     b"kernel_init_freeable"):
            stop(symbols[name])

        if timing is None:
            return
        poll = symbols[b"rk312x_lcdc_poll_vblank"] + 0x28
        stop(poll)
        if not timing:
            for _ in range(2):
                registers = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
                self.assertFalse(registers[2] & 4)
                self.assertEqual(request(sock, "s")[:3], b"T05")
                stop(poll)
            return
        self.assertEqual(stop(symbols[b"populate_rootfs"]), symbols[b"populate_rootfs"])
        lr = struct.unpack_from("<15I", bytes.fromhex(request(sock, "g").decode()))[14]
        self.assertEqual(lr, symbols[b"do_one_initcall"] + 0x34)
        self.assertEqual(stop(lr), 0)

        # The kernel copies DDR routines to the DT's executable SRAM.
        # Without backing for that bank, ddrfreq_init faults before exec.
        if sd:
            for name in (b"pl330_probe", b"dw_mci_edmac_init", b"mmc_blk_probe", b"msdos_partition"):
                stop(symbols[name], timeout=20)
            stop(symbols[b"add_partition"])
            regs = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
            # ARM EABI passes the first sector in r2:r3 and the length on the stack.
            self.assertEqual(regs[1:4], (1, 0x2340, 0))
            compare(sock, regs[13], struct.pack("<Q", 0x45ab))
        stop(symbols[b"ddrfreq_init"], timeout=20)
        compare(sock, stop(symbols[b"run_init_process"], timeout=20), b"/init\0")

        def arguments():
            return struct.unpack_from("<4I", bytes.fromhex(request(sock, "g").decode()))

        def stdout():
            self.assertEqual(stop(symbols[b"sys_write"]), 1)
            _, buf, size, _ = arguments()
            self.assertTrue(0 < size < 128)
            line = bytes.fromhex(request(sock, f"m{buf:x},{size:x}").decode())
            self.assertEqual(request(sock, "s")[:3], b"T05")
            return line

        self.assertEqual(stdout(), b"MID4X10: recovery diagnostic entered\n")
        stop(symbols[b"sys_mount"])
        source, target, kind, flags = arguments()
        compare(sock, source, b"proc\0")
        compare(sock, target, b"/proc\0")
        compare(sock, kind, b"proc\0")
        self.assertEqual(flags, 15)  # read-only, nosuid, nodev, noexec
        self.assertEqual(stdout(), b"3.10.0")
        self.assertEqual(stdout(), b"\n")
        self.assertRegex(stdout(), rb"^MemTotal: +[1-9][0-9]* kB$")
        self.assertEqual(stdout(), b"\n")
        if sd:
            stop(symbols[b"sys_mount"])
            source, target, kind, flags = arguments()
            compare(sock, source, b"sysfs\0")
            compare(sock, target, b"/sys\0")
            compare(sock, kind, b"sysfs\0")
            self.assertEqual(flags, 15)
            path = stop(symbols[b"sys_open"])
            compare(sock, path, b"/sys/block/mmcblk0/device/type\0")
            self.assertEqual(arguments()[1], 0)
            self.assertEqual(stop(symbols[b"sys_read"]), 3)
            _, media, size, _ = arguments()
            self.assertEqual(size, 8)
            ret = struct.unpack_from("<15I", bytes.fromhex(request(sock, "g").decode()))[14]
            self.assertEqual(stop(ret), 3)
            compare(sock, media, b"SD\n")
            if mmc:
                # Model the tablet's internal medium in PID 1's private read buffer.
                self.assertEqual(request(sock, f"M{media:x},4:4d4d430a"), b"OK")
                registers = bytearray.fromhex(request(sock, "g").decode())
                struct.pack_into("<I", registers, 0, 4)
                self.assertEqual(request(sock, "G" + registers.hex()), b"OK")
                for name in (b"sys_open", b"sys_mount"):
                    self.assertEqual(request(sock, f"Z1,{symbols[name]:x},4"), b"OK")
                self.assertEqual(stdout(), b"MID4X10: SD sector read failed\n")
                self.assertEqual(stdout(), b"MID4X10: diagnostic failed\n")
                stop(symbols[b"sys_pause"])
                return
            stop(symbols[b"sys_mount"])
            source, target, kind, flags = arguments()
            compare(sock, source, b"devtmpfs\0")
            compare(sock, target, b"/dev\0")
            compare(sock, kind, b"devtmpfs\0")
            self.assertEqual(flags, 0)
            path_result = stop(symbols[b"sys_open"])
            path, flags = arguments()[:2]
            self.assertEqual(path_result, path)
            compare(sock, path, b"/dev/mmcblk0\0")
            self.assertEqual(flags, 0)  # O_RDONLY
            self.assertEqual(stop(symbols[b"sys_lseek"]), 3)
            fd_arg, position, whence, _ = arguments()
            self.assertEqual((fd_arg, position, whence), (3, 0x2340 * BLOCK, 0))
            self.assertEqual(stop(symbols[b"sys_read"]), 3)
            read_fd, _, count, _ = arguments()
            self.assertEqual((read_fd, count), (3, BLOCK))
            if corrupt:
                self.assertEqual(stdout(), b"MID4X10: SD sector read failed\n")
                self.assertEqual(stdout(), b"MID4X10: diagnostic failed\n")
                stop(symbols[b"sys_pause"])
                return
            self.assertEqual(stdout(), b"MID4X10: SD sector verified\n")
        self.assertEqual(stdout(), b"MID4X10: recovery diagnostic waiting\n")
        stop(symbols[b"sys_pause"])

    def check_memblock(self, sock, symbols, phys_offset, dtb, tree_size, base, size):
        from qemu_handoff import compare

        # Pinned 32-bit 3.10 layout. Check both table pointers and totals
        # before comparing the actual intervals. No guest pointers followed.
        memory = [(0x60000000, 1 << 30)]
        code = symbols[b"_stext"] + phys_offset
        reserved = [(0x60004000, 0x4000), (code, 0x60ecb9fc - code),
                    (dtb, tree_size), (base, size),
                    (0x7f000000, 16 << 20), (0x9d400000, 40 << 20)]
        header = struct.pack("<I", 0x80000000)
        tables = ((b"memblock_memory_init_regions", memory),
                  (b"memblock_reserved_init_regions", reserved))
        for key, regions in tables:
            header += struct.pack("<4I", len(regions), 128, sum(n for _, n in regions), symbols[key])
        compare(sock, symbols[b"memblock"], header)
        for key, regions in tables:
            compare(sock, symbols[key], b"".join(struct.pack("<II", *region) for region in regions))
        compare(sock, symbols[b"initrd_start"], struct.pack("<I", base - phys_offset))
        compare(sock, symbols[b"initrd_end"], struct.pack("<I", base + size - phys_offset))

    def recovery_handoff(self, diagnostic=None):
        import subprocess
        from check_fdt_relocation import relocate
        from check_radio import cells
        from check_stock import RECOVERY, align, inspect, read_local
        from stock_preboot import PMU
        from stock_slot_reads import RECOVERY_LBA

        tree = read_local(Path(os.environ["STOCK_DTB"]), 0x20000)
        image = read_local(Path(os.environ["STOCK_RECOVERY"]), RECOVERY)
        if diagnostic is not None:
            from pack_probe import reproduce
            stock_kernel, resource = reproduce(image, RECOVERY, tree)
            image = pack(stock_kernel, diagnostic, resource, RECOVERY)
        kernel, _, size, _ = inspect(image, RECOVERY, tree)
        offset = PAGE + align(len(kernel))
        initrd = image[offset:offset + size]
        self.disk.seek(FW_BASE * BLOCK)
        record = self.disk.read(4096)
        with tempfile.TemporaryDirectory() as tmp:
            card = Path(tmp) / "sd.raw"
            with card.open("wb") as disk:
                for lba, data in ((64, headers()[2]), (FW_BASE, record),
                                  (MISC, b"boot-recovery"), (RECOVERY_LBA, image)):
                    disk.seek(lba * BLOCK)
                    disk.write(data)
            vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True, single_bank=True)
            entries = []
            address, ramdisk, result = relocate(
                self.payload, tree, ramdisk_size=size, prepare=lambda _: tree, parameter=self.line,
                storage=(0x40000, 1), on_entry=entries.append, relocated=(vm, kernel, initrd),
                sd_image=card, selector_record=True, single_bank=True, recovery=True)
            self.assertEqual(entries, [(0, 3066, 0x65600000, DEST + 0x5b34, 0x62000000)])
            self.assertEqual((address, ramdisk), (0x65600000, 0x65bf0000))
            self.assertFalse(any(lo <= PMU <= hi for lo, hi, _ in vm.mem_regions()))
            path = Path(tmp) / "result.dtb"
            path.write_bytes(result)
            self.assertEqual(cells(path, "/memory", "reg"), (0x60000000, 1 << 30))
            self.assertEqual(cells(path, "/chosen", "linux,initrd-start"), (ramdisk,))
            self.assertEqual(cells(path, "/chosen", "linux,initrd-end"), (ramdisk + size,))
            line = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"]).rstrip(b"\n")
            args = line.split()
            self.assertEqual([x for x in args if x.startswith(b"storagemedia=")], [b"storagemedia=sd"])
            self.assertFalse(any(x.startswith(b"initrd=") for x in args))
            self.assertEqual([x for x in args if x.startswith(b"mtdparts=")],
                             [self.line.split()[-1].replace(b":", b":0x00002000@0x00000000(parameter),", 1)])
            return entries[0], kernel, result, ramdisk, initrd, line

    def test_recovery_needs_stored_selector_and_single_bank(self):
        from check_fdt_relocation import relocate
        for options in ({}, dict(selector_record=True), dict(single_bank=True)):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "stored single-bank"):
                relocate(self.payload, b"", recovery=True, **options)

    def test_bad_resource(self):
        from check_fdt_relocation import SOURCE
        tree = struct.pack(">II", 0xd00dfeed, 513).ljust(513, b"\0")
        start = 4 * PAGE
        for offset, data, error in (
                (24, struct.pack("<I", 3 * BLOCK), "resource extent"),
                (start, b"XXXX", "rejected Android slot"),
                (start + BLOCK + 4, b"wrong", "rejected Android slot"),
                (start + BLOCK + 260, struct.pack("<I", 4), "sector request"),
                (start + BLOCK + 264, struct.pack("<I", 514), "DTB descriptor"),
                (start + 3 * BLOCK + 512, b"X", "tree differs")):
            with self.subTest(offset=offset):
                self.resource_slot(tree)
                self.disk.seek(BOOT_LBA * BLOCK + offset)
                self.disk.write(data)
                with self.assertRaisesRegex(ValueError, error):
                    self.replay((tree, SOURCE))

    @unittest.skipUnless(os.getenv("SD_DTB"), "needs the board SD tree")
    def test_sd_entry_matches_linked_loader(self):
        from check_fdt_relocation import relocate
        from qemu_early import TRUST_BASE, TRUST_SIZE
        tree = Path(os.environ["SD_DTB"]).read_bytes()
        self.resource_slot(tree)
        jumps = []
        options = dict(prepare=lambda _: tree, parameter=self.line, storage=(0x40000, 1),
                       ramdisk_size=len(self.ram), excluded=(TRUST_BASE, TRUST_SIZE), on_entry=jumps.append)
        linked = relocate(self.payload, tree, **options)
        vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "card"
            with image.open("wb") as target:
                for lba, size in ((FW_BASE, 128 * BLOCK), (BOOT_LBA, BOOT)):
                    self.disk.seek(lba * BLOCK)
                    target.seek(lba * BLOCK)
                    target.write(self.disk.read(size))
            result = relocate(self.payload, tree, relocated=(vm, self.kernel, self.ram), sd_image=image, **options)
        self.assertEqual(result, linked)
        self.assertEqual(jumps, [(0, 3066, linked[0], lr, 0x62000000) for lr in (0x60005b34, 0x6594eb34)])

    def test_controller_retries(self):
        read = self.disk.read
        for failures in (1, 2, 3):
            attempts = []

            def transfer(size):
                if self.disk.tell() == BOOT_LBA * BLOCK + PAGE:
                    attempts.append(size)
                    if len(attempts) <= failures:
                        if failures == 1:
                            raise OSError("read failed")
                        return read(size - BLOCK)
                return read(size)

            self.disk.read = transfer
            if failures == 3:
                with self.assertRaisesRegex(ValueError, "rejected Android slot"):
                    self.replay()
            else:
                self.replay()
            self.assertEqual(attempts, [33 * BLOCK] * min(3, failures + 1))

    def test_wrong_magic(self):
        self.disk.seek(BOOT_LBA * BLOCK)
        self.disk.write(b"BADMAGIC")
        with self.assertRaisesRegex(ValueError, "rejected Android slot"):
            self.replay()

    def test_damaged_ramdisk(self):
        self.disk.seek(BOOT_LBA * BLOCK + 3 * PAGE)
        self.disk.write(b"X")
        with self.assertRaisesRegex(ValueError, "payload differs"):
            self.replay()
