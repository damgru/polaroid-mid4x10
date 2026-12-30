"""Optional early boot experiments for the physical kernel profile."""
from contextlib import redirect_stdout
import io
import os
import shutil
import subprocess
import tempfile
import struct
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from qemu_early import (FIRST_STAGE, INIT_PC, android_entry, check_dw_card, check_empty_slot, check_first_stage, check_gic, check_sd,
                        check_pid1, check_sched_clock, check_sd_wait, check_tick, early, page_set, policy_capability, regions, service_state,
                        check_graphics_services, check_vm_display, varied_frames, virt_sched_clock, virt_psci_tree,
                        check_user_time, cpu_user_ns, guest_modules, check_vm_rng, seeder_timeout, virt_rng_tree)
from qemu_handoff import check_rng_transfer
from qemu_early import check_dw_seeder, check_seeder_exec, trace_seeder, UID, rockchip_fdt, verify_slot
from sd_boot import sd_bootconfig


class InitTest(unittest.TestCase):
    def test_stop_on_first_zygote_exit_sample(self):
        from qemu_early import second_stage
        record = b"init: Service 'zygote' (pid 320) received SIGKILL"
        for profile in ("vm-boot-property", "vm-check-data", "vm-system-server"):
            read = Mock(return_value=record.ljust(1024, b"\0"))
            with patch("qemu_early.exec_second_stage"), patch("qemu_early.request", return_value=b"T02"):
                with self.assertRaisesRegex(ValueError, "zygote exited"):
                    second_stage(Mock(), {}, read, None, 4096, 1024, dw_services=profile)
            read.assert_called_once_with(4096, 1024)

    def test_boot_property_restores_debugger_timeout(self):
        from qemu_early import second_stage
        for profile in ("vm-boot-property", "vm-check-data", "vm-system-server"):
            sock = Mock()
            sock.gettimeout.return_value = 30
            with patch("qemu_early.exec_second_stage", side_effect=TimeoutError), self.assertRaises(TimeoutError):
                second_stage(sock, {}, None, None, 0, 0, dw_services=profile)
            calls = [args[0] for args, kwargs in sock.settimeout.call_args_list]
            self.assertEqual(calls, [120, 30] if profile != "vm-system-server" else [])

    def test_memfd_capability_ring_samples(self):
        marker = b"SELinux:  policy capability memfd_class="
        for value in (b"0", b"1"):
            self.assertEqual(policy_capability((marker + value + b"\0") * 3), value.decode())
        for incomplete in (b"", marker, marker + b"10", b"memfd_class=1"):
            self.assertEqual(policy_capability(incomplete), "unobserved")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            policy_capability(marker + b"1\0" + marker + b"0")

    def test_second_stage_and_distinct_keystore_crashes(self):
        parts = (b"init: init second stage started!", b"EXT4-fs (mmcblk0p3): mounted filesystem",
                 b"servicemanager: ready", b"logd.auditd: start")
        good = b"\n".join(parts)
        first = b"init: Service 'keystore2' (pid 101) received SIGABRT"
        second = first.replace(b"101", b"205")
        waiting = b"Waited one second for android.security.maintenance"
        self.assertEqual(service_state(good), "services")
        self.assertEqual(service_state(good + first + first + waiting), "services")
        self.assertEqual(service_state(good + first + second), "services")
        failure = good + first + second + waiting
        self.assertEqual(service_state(failure), "blocked")
        for marker in parts:
            self.assertIsNone(service_state(failure.replace(marker, b"")))
        with self.assertRaises(ValueError):
            service_state(good + b"Kernel panic")

    def test_slot_rejects_mixed_inputs_before_boot(self):
        blob = sd_bootconfig(b"first stage", UID)
        verify_slot(b"kernel", b"first stage", UID, b"kernel", blob)
        with self.assertRaisesRegex(ValueError, "slot kernel"):
            verify_slot(b"kernel", b"first stage", UID, b"other", blob)
        for payload, uid in ((b"other", UID), (b"first stage", UID[:-1] + "0")):
            with self.assertRaisesRegex(ValueError, "slot initrd"):
                verify_slot(b"kernel", payload, uid, b"kernel", blob)
        with self.assertRaisesRegex(ValueError, "stock slot needs"):
            early(Path("unused"), stock_slot=("boot", "recovery", "param"))

    def test_guard_needs_complete_board_profile(self):
        profile = dict(boot_cpu_only=True, qemu_sd_guard=True, product=Path("product"),
                       tablet_system=Path("system.raw"), stock_slot=("boot", "recovery", "parm"),
                       loader_args="android", trust_gap=True)
        for key in ("boot_cpu_only", "tablet_system", "stock_slot", "loader_args", "trust_gap"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "SD guard requires"):
                early(Path("unused"), **{k: v for k, v in profile.items() if k != key})
        with self.assertRaisesRegex(ValueError, "SD guard requires"):
            early(Path("unused"), **dict(profile, loader_args="stock"))
        with self.assertRaisesRegex(ValueError, "boot CPU isolation"):
            early(Path("unused"), **profile, qemu_dual=True)

    def test_seeder_exec_requires_exact_arm_arguments(self):
        image = bytearray(1024)
        expected = [b"/system/bin/prng_seeder", b"--timeout-ms", b"5000",
                    b"--retry-interval-ms", b"100"]

        def arguments(values):
            image[:] = bytes(len(image))
            for i, value in enumerate(values):
                offset = 256 + 64 * i
                struct.pack_into("<I", image, 64 + i * 4, offset)
                image[offset:offset + len(value)] = value

        def read(addr, size):
            return image[addr:addr + size]

        arguments(expected)
        self.assertTrue(check_seeder_exec(read, 256, 64))
        self.assertFalse(check_seeder_exec(read, 320, 64))
        for values in (expected[:1], expected[:-1], expected + [b"extra"],
                       expected[:-1] + [b"1000"], expected[:2] + [b"0"] + expected[3:]):
            arguments(values)
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, "argument"):
                check_seeder_exec(read, 256, 64)

    def test_exec_trace_rejects_task_switch_and_error(self):
        symbols = {"sys_execve": 1, "bprm_execve": 2, "__per_cpu_offset": 3,
                   "__entry_task": 0xc1234000}

        def regs(sp, status=0):
            return struct.pack("<I48xI", status, sp).hex().encode()

        caller = 0xc0001000
        other = 0xc0002000
        for entered, exited, status, reason in (
                (other, caller, 0, "different task entered"),
                (caller, other, 0, "different task returned"),
                (caller, caller, 1, "exec failed")):
            tasks = iter([caller, entered, exited])

            def read(address, size):
                self.assertEqual(size, 4)
                if address == 3:
                    return struct.pack("<I", 0x400)
                self.assertEqual(address, 0xc1234400)
                return struct.pack("<I", next(tasks))

            snapshots = [regs(8192), regs(8128), regs(8128, status)]
            with self.subTest(reason=reason), patch("qemu_early.request", side_effect=snapshots), \
                    patch("qemu_early.check_seeder_exec", return_value=True), \
                    self.assertRaisesRegex(ValueError, reason):
                trace_seeder(None, symbols, read, Mock(return_value=4))

    def test_seeder_trace_needs_one_cpu_and_tablet_image(self):
        for options in ({}, {"qemu_dual": True, "tablet_system": Path("system.raw")},
                        {"qemu_sd_guard": True, "tablet_system": Path("system.raw")}):
            with self.assertRaisesRegex(ValueError, "seeder exec trace"):
                early(Path("unused"), check_seeder=True, **options)

    def test_tablet_card_needs_a_product_and_its_own_mode(self):
        with self.assertRaisesRegex(ValueError, "requires"):
            early(Path("unused"), tablet_system=Path("system.raw"))
        with self.assertRaisesRegex(ValueError, "one SD mode"):
            early(Path("unused"), tablet_system=Path("system.raw"), synthetic_sd=True)

    def test_vkms_requires_matching_hal_clients(self):
        log = (b"[drm] Initialized vkms 1.0.0 for vkms on minor 0\n"
               b"Loaded kernel module /lib/modules/vkms.ko\n"
               b"started service 'vendor.graphics.allocator' has pid 314\n"
               b"started service 'vendor.hwcomposer-3' has pid 317\n"
               b"servicemanager: Caller(pid=314,uid=1000,sid=u:r:hal_graphics_allocator_default:s0) Found "
               b"android.hardware.graphics.allocator.IAllocator/default in device VINTF manifest.\n"
               b"servicemanager: Caller(pid=317,uid=1000,sid=u:r:hal_graphics_composer_default:s0) Found "
               b"android.hardware.graphics.composer3.IComposer/default in device VINTF manifest.\n"
               b"started service 'surfaceflinger' has pid 331\nstarted service 'zygote' has pid 312")
        check_vm_display(log)
        lvds = log.split(b"vkms.ko\n", 1)[1]
        check_graphics_services(lvds + b"\0" + lvds)
        animation = (lvds + b"\0init: ... started service 'bootanim' has pid 467\0"
                     b"init: Control message: Processed ctl.start for 'bootanim' from pid: 331 "
                     b"(/system/bin/surfaceflinger)\0")
        check_graphics_services(animation * 2, animation=True)
        for bad in (lvds, animation.replace(b"pid: 331", b"pid: 332"),
                    animation.replace(b"pid 467", b"pid 312"),
                    animation.replace(b"/system/bin/surfaceflinger", b"/vendor/bin/other"),
                    animation + b"started service 'bootanim' has pid 510",
                    animation + b"init: Service 'bootanim' (pid 467) received SIGABRT",
                    animation + b"init: Service 'bootanim' (pid 467) exited with status 1"):
            with self.assertRaises(ValueError):
                check_graphics_services(bad, animation=True)
        for bad in (lvds.replace(b"allocator_default", b"composer_default"),
                    lvds.replace(b"pid=317", b"pid=318"), lvds.replace(b"zygote", b"missing"),
                    lvds.replace(b"pid 331", b"pid 312"), lvds + b"\0started service 'zygote' has pid 640",
                    lvds + b"\0init: Service 'surfaceflinger' (pid 331) received SIGABRT"):
            with self.assertRaises(ValueError):
                check_graphics_services(bad)
        for marker in (b"minor 0", b"vkms.ko", b"pid=314", b"IComposer", b"surfaceflinger", b"zygote"):
            with self.assertRaises(ValueError):
                check_vm_display(log.replace(marker, b"wrong"))
        with self.assertRaises(ValueError):
            check_vm_display(log + b"init: Service 'vendor.graphics.allocator' exited")
        with self.assertRaisesRegex(ValueError, "VKMS needs"):
            early(Path("unused"), qemu_vkms=Path("vkms.ko"))

    def test_vkms_snapshot_deduplication(self):
        frame = b"MID4X10 VKMS 1024x600 planes=1 varied=1 crc=7bc5c15d"
        second = frame.replace(b"7bc5c15d", b"0123abcd")
        self.assertEqual(varied_frames(frame + b"5d" + frame + second), {b"7bc5c15d", b"0123abcd"})
        for invalid in (frame[:-1], frame.replace(b"planes=1", b"planes=0"),
                        frame.replace(b"varied=1", b"varied=0"), frame.replace(b"600", b"640")):
            self.assertFalse(varied_frames(invalid))
        for seconds in (-5, 0, 7, 605):
            with self.assertRaisesRegex(ValueError, "VKMS timing"):
                early(Path("unused"), qemu_vkms=Path("vkms.ko"), vkms_seconds=seconds)
        with self.assertRaisesRegex(ValueError, "VKMS timing"):
            early(Path("unused"), vkms_seconds=240)

    def test_android_thumb_entry(self):
        data = bytearray(52)
        data[:7] = b"\x7fELF\1\1\1"
        struct.pack_into("<HH", data, 16, 2, 40)
        struct.pack_into("<I", data, 24, 0x260dc1)
        self.assertEqual(android_entry(data), 0x260dc0)
        for invalid in (b"", data[:25], data[:24] + bytes(28), bytes(24) + data[24:]):
            with self.assertRaises(ValueError):
                android_entry(invalid)

    def test_missing_disk_is_not_a_recovery_or_early_failure(self):
        start, wait, timeout, failure = FIRST_STAGE
        log = b"\n".join((start, wait + b"10007ms", timeout, failure))
        self.assertEqual(check_first_stage(log), 10007)
        for invalid in (log.replace(wait, b""), log.replace(timeout, b""), log.replace(start, b"") + start,
                        log.replace(b"10007ms", b"100ms"), log + b"Kernel panic", log + b"First stage mount skipped"):
            with self.assertRaises(ValueError):
                check_first_stage(invalid)

    def test_synthetic_card_requires_uuid_and_ordered_mounts(self):
        controller = b"mmc0: SDHCI controller on PCI [0000:00:01.0]"
        parts = b"mmcblk0: p1 p2 p3 p4"
        boot = b"init: Boot device 3f000000.pcie/pci0000:00/0000:00:01.0/mmc_host/mmc0/mmc0:abcd found via partition UUID"
        meta = b"EXT4-fs (mmcblk0p4): mounted filesystem"
        system = b"EXT4-fs (mmcblk0p2): mounted filesystem"
        head = b"\n".join((controller, parts, FIRST_STAGE[0]))
        good = b"\n".join((head, boot, meta, system))
        check_sd(good, True)
        for marker in (controller, parts, FIRST_STAGE[0], boot, meta, system):
            with self.assertRaises(ValueError):
                check_sd(good.replace(marker, b""), True)
        for invalid in (good + b"Kernel panic", good + FIRST_STAGE[2], good.replace(meta, b"") + meta,
                        good.replace(b"3f000000.pcie", b"unrelated")):
            with self.assertRaises(ValueError):
                check_sd(invalid, True)
        failure = head + FIRST_STAGE[1] + b"10009ms" + FIRST_STAGE[2] + FIRST_STAGE[3]
        self.assertEqual(check_sd(failure, False), 10009)
        for invalid in (failure.replace(parts, b""), failure + boot, failure + meta, good):
            with self.assertRaises(ValueError):
                check_sd(invalid, False)

    def test_synthetic_card_needs_both_inputs(self):
        for product, stock in ((None, None), (Path("product"), None), (None, Path("stock"))):
            with self.assertRaisesRegex(ValueError, "synthetic SD requires"):
                early(Path("unused"), full_stock=stock, product=product, synthetic_sd=True)

    def test_requires_user_mode_getpid_result_and_marker(self):
        regs = [0] * 17
        regs[0] = regs[5] = 1
        regs[6:8] = [0x31260147, 20]
        regs[15:] = [INIT_PC + 20, 0x10]
        check_pid1(struct.pack("<17I", *regs))
        for index, wrong in ((0, 0), (5, 2), (6, 0), (7, 1), (15, INIT_PC), (16, 0x13), (16, 0x30)):
            invalid = regs.copy()
            invalid[index] = wrong
            with self.assertRaises(ValueError):
                check_pid1(struct.pack("<17I", *invalid))
        with self.assertRaises(ValueError):
            check_pid1(b"")


class GicTest(unittest.TestCase):
    def test_virtual_rng_needs_tablet(self):
        with self.assertRaisesRegex(ValueError, "needs --tablet-system"):
            early(Path("unused"), qemu_rng=Path("virt-rng"))

    def test_seeder_open_and_initialization_failures(self):
        self.assertIsNone(seeder_timeout(b"Conditioner init failed: retrying"))
        self.assertIn("timed out on", seeder_timeout(b"Timed out opening hwrng /dev/hw_random"))
        self.assertIn("opened /dev/hw_random", seeder_timeout(b"Timed out initializing conditioner"))

    def test_dw_seeder(self):
        start = b"init: ... started service 'prng_seeder' has pid 220\n"
        check_dw_seeder(start * 2)
        for log in (b"", start + start.replace(b"220", b"244"),
                    start + b"init: cannot execv('/system/bin/prng_seeder'). Permission denied",
                    start + b"init: Service 'prng_seeder' (pid 220) exited with status 127",
                    start + b"Timed out initializing conditioner"):
            with self.assertRaises(ValueError):
                check_dw_seeder(log)

    def test_dw_jitter(self):
        init = b"jent-init conditioned 192 bytes"
        client = b"jent-init client received 496 bytes and EOF"
        check_dw_seeder(init + client, jitter=True)
        for log in (init, client, init + client.replace(b"496", b"495"),
                    init + client + b"prng_seeder: launch terminated"):
            with self.assertRaises(ValueError):
                check_dw_seeder(log, jitter=True)

    def test_virtual_rng_evidence(self):
        core = b"Loaded kernel module /lib/modules/rng-core.ko\n"
        rng = b"Loaded kernel module /lib/modules/virtio-rng.ko\n"
        root = b"init: Switching root\n"
        start = b"init: ... started service 'prng_seeder' has pid 121\n"
        log = core + rng + root + start
        check_vm_rng(log * 2)
        check_vm_rng(rng + root + start, builtin_rng=True)
        for bad in (log, root + start, root + rng + start, rng + root + start + core):
            with self.assertRaises(ValueError):
                check_vm_rng(bad, builtin_rng=True)
        with self.assertRaises(ValueError):
            check_vm_rng(rng + root + start)
        for bad in (core + root + rng + start, rng + core + root + start, log + start.replace(b"121", b"221"),
                    log + b"prng_seeder: Hanging forever", log + b"Service 'prng_seeder' (pid 121) exited",
                    log + b"Timed out initializing conditioner",
                    log + b"Timed out opening hwrng /dev/hw_random", log + b"prng_seeder: launch terminated"):
            with self.assertRaises(ValueError):
                check_vm_rng(bad)
        event = b"virtio_rng_pushed rng 0x1234: 64 bytes pushed\n"
        check_rng_transfer(event)
        for bad in (b"", event.replace(b"64", b"0"), event.replace(b"pushed", b"request")):
            with self.assertRaises(ValueError):
                check_rng_transfer(bad)

    @unittest.skipUnless(os.getenv("BUILTIN_RNG_LOGS"), "needs the dual SD guest with built-in hwrng")
    def test_builtin_rng_guest(self):
        from monitor_slot import check_dual_monitor, verify_slot_boot
        logs = Path(os.environ["BUILTIN_RNG_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        secure = (logs / "secure.log").read_bytes()
        check_dual_monitor(normal, secure)
        verify_slot_boot(normal, secure)
        check_vm_rng(normal, builtin_rng=True)
        check_rng_transfer((logs / "rng.trace").read_bytes())
        with self.assertRaises(ValueError):
            check_vm_rng(normal)

    def test_power_only_first_stage(self):
        module = ("lib/modules/mid4x10_power_test.ko", 0o100644, b"arm")
        with patch("monitor_slot.health_modules", return_value=[module]):
            entries = guest_modules(Path("unused"), health=Path("fixture"))
        self.assertEqual(entries, [("lib", 0o40755, b""), ("lib/modules", 0o40755, b""),
                                   ("lib/modules/modules.options", 0o100644, b""), module])

    def test_crypto_first_stage_includes_module_directories(self):
        from qemu_early import crypto_modules
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".config").write_text("CONFIG_ARM=y\nCONFIG_MODULES=y\nCONFIG_PM=y\n"
                                         "CONFIG_HW_RANDOM=y\n# CONFIG_HW_RANDOM_VIRTIO is not set\n")
            with patch("qemu_early.subprocess.run"), patch("ram.rng_fault.build_guest", return_value=b"arm"), \
                    patch("qemu_early.cells", return_value=(0x0b000000,)) as cells:
                entries = crypto_modules(root, root / "driver", root / "emulator")
                self.assertEqual(entries[:2], [("lib", 0o40755, b""), ("lib/modules", 0o40755, b"")])
                files = {path: data for path, _, data in entries}
                self.assertEqual(files["lib/modules/modules.load"], b"rk_rng_guest.ko\n")
                self.assertEqual(files["lib/modules/rk_rng_guest.ko"], b"arm")
                cells.return_value = (0,)
                with self.assertRaisesRegex(ValueError, "virtual Crypto v1 window"):
                    crypto_modules(root, root / "driver", root / "emulator")

    def test_virtual_rng_module_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            release = build / "include/config/kernel.release"
            release.parent.mkdir(parents=True)
            release.write_text("7.3.9\n")
            rng = build / "virt-rng"
            rng.mkdir()
            for name in ("rng-core", "virtio-rng", "vkms"):
                elf = b"\x7fELF\1\1\1" + bytes(9) + struct.pack("<HH", 1, 40)
                data = elf + b"name=" + name.replace("-", "_").encode() + b"\0vermagic=7.3.9 SMP\0"
                (rng / (name + ".ko")).write_bytes(data + b"MID4X10 VKMS\0")
            for vkms in (None, rng / "vkms.ko"):
                entries = guest_modules(build, vkms, rng)
                files = {path: data for path, _, data in entries}
                self.assertEqual(len(files), len(entries))
                self.assertEqual(files["lib/modules/modules.dep"],
                                 b"rng-core.ko:\nvirtio-rng.ko: rng-core.ko\n" + (b"vkms.ko:\n" if vkms else b""))
                self.assertEqual(files["lib/modules/modules.load"],
                                 b"virtio-rng.ko\n" + (b"vkms.ko\n" if vkms else b""))
            with self.assertRaisesRegex(ValueError, "duplicate RNG"):
                guest_modules(build, None, rng, builtin_rng=True)
            (rng / "rng-core.ko").rename(rng / "saved.ko")
            with self.assertRaisesRegex(ValueError, "local ARM RNG"):
                guest_modules(build, None, rng)
            files = {path: data for path, _, data in guest_modules(build, None, rng, builtin_rng=True)}
            self.assertNotIn("lib/modules/rng-core.ko", files)
            self.assertEqual(files["lib/modules/modules.dep"], b"virtio-rng.ko:\n")
            self.assertEqual(files["lib/modules/modules.load"], b"virtio-rng.ko\n")
            (rng / "saved.ko").rename(rng / "rng-core.ko")
            release.write_text("other\n")
            with self.assertRaisesRegex(ValueError, "wrong ARM RNG"):
                guest_modules(build, None, rng)

    def test_dual_needs_tablet(self):
        with self.assertRaisesRegex(ValueError, "needs --tablet-system"):
            early(Path("unused"), qemu_dual=True)

    def test_user_time_on_both_cpus(self):
        syms = {"__per_cpu_offset": 0x100, "kernel_cpustat": 0xc1000000}
        memory = {0x100: struct.pack("<2I", 0xff800000, 0x1000),
                  0xc0800000: struct.pack("<2Q", 1 << 33, 5),
                  0xc1001000: struct.pack("<2Q", 3, 10)}
        start = cpu_user_ns(syms, lambda addr, size: memory[addr][:size])
        self.assertEqual(start, [(1 << 33) + 5, 13])
        check_user_time(start, [start[0] + 1, 14])
        for end in ([start[0] + 1, 13], [start[0], 14], [0, 0], [100]):
            with self.assertRaisesRegex(ValueError, "both CPUs"):
                check_user_time(start, end)
        memory[0x100] = bytes(8)
        with self.assertRaisesRegex(ValueError, "shared"):
            cpu_user_ns(syms, lambda addr, size: memory[addr][:size])

    def test_scheduler_clock_must_advance(self):
        check_sched_clock(456, 457)
        for start, end in ((0, 1), (456, 456), (457, 456)):
            with self.assertRaisesRegex(ValueError, "scheduler clock"):
                check_sched_clock(start, end)

    def test_physical_ppi_and_exactly_one_tick(self):
        check_tick(30, 26, 26, 0xffffffff, 0)
        for args in ((27, 26, 26, 0, 1), (30, 25, 26, 0, 1), (30, 0, 0, 0, 1),
                     (30, 26, 26, 4, 4), (30, 26, 26, 4, 6)):
            with self.assertRaises(ValueError):
                check_tick(*args)

    def test_empty_slot_requires_a_working_host(self):
        host = b"dwmmc_rockchip 10214000.mmc: "
        lines = [b"rockchip-gpio 20084000.gpio: probed /pinctrl/gpio@20084000",
                 host + b"Using PIO mode.", host + b"Version ID is 240a",
                 host + b"DW MMC controller at irq 38,32 bit host data width,256 deep fifo",
                 host + b"Got CD GPIO", b"mmc_host mmc0: Bus speed = 187500Hz"]
        log = b"\0".join(lines)
        check_empty_slot(log)
        for irq in (b"37", b"39"):
            check_empty_slot(log.replace(b"irq 38", b"irq " + irq))
        for bad in (log.replace(b"irq 38", b"irq 0"), log.replace(b"32 bit", b"16 bit"),
                    log + lines[3].replace(b"irq 38", b"irq 39")):
            with self.assertRaises(ValueError):
                check_empty_slot(bad)
        card = (b"mmc0: new high speed SDHC card at address 1234",
                b"mmcblk0: mmc0:1234 QEMU! 4.00 GiB", b"mmcblk0: p1 p2 p3 p4",
                FIRST_STAGE[0], b"init: Boot device 10214000.mmc/mmc_host/mmc0/mmc0:1234 found via partition UUID",
                b"EXT4-fs (mmcblk0p4): mounted filesystem", b"EXT4-fs (mmcblk0p2): mounted filesystem")
        full = log + b"\0".join(card)
        check_dw_card(full)
        loads = [b"init: Loaded kernel module /lib/modules/" + name + b".ko\n" for name in
                 (b"mid4x10_gpio", b"crc-ccitt", b"btrtl", b"hci_uart", b"libarc4", b"r8723bs")]
        radio = b"".join(loads)
        valid = full.replace(card[4], radio + card[4])
        check_dw_card(valid, radio=True)
        driver = b"init: Loaded kernel module /lib/modules/silead.ko\n"
        combined = valid.replace(card[4], driver + card[4])
        check_dw_card(combined, radio=True, silead=True)
        for bad in (valid, valid + driver, combined.replace(driver, driver * 2),
                    combined.replace(b"silead.ko", b"silead.ko.old"), combined + b"mid4x10_touch_test.ko"):
            with self.assertRaisesRegex(ValueError, "Silead"):
                check_dw_card(bad, radio=True, silead=True)
        for bad in (full, radio + full, full + radio, valid.replace(loads[5], loads[5] * 2),
                    valid.replace(b"r8723bs.ko", b"r8723bs.ko.old"),
                    valid.replace(loads[4] + loads[5], loads[5] + loads[4])):
            with self.assertRaisesRegex(ValueError, "radio module"):
                check_dw_card(bad, radio=True)
        larger = full.replace(b"4.00 GiB", b"8.00 GiB")
        check_dw_card(larger, gib=8)
        for sectors, label in ((15523840, b"7.40 GiB"), (31116288, b"14.8 GiB"), (67107840, b"32.0 GiB")):
            check_dw_card(full.replace(b"4.00 GiB", label), sectors=sectors)
            with self.assertRaisesRegex(ValueError, "missing SDHC"):
                check_dw_card(full, sectors=sectors)
        boundary = full.replace(b"4.00 GiB", b"32.0 GiB")
        extended = boundary.replace(b"SDHC card", b"SDXC card")
        check_dw_card(extended, sectors=67108864)
        with self.assertRaisesRegex(ValueError, "missing SDXC"):
            check_dw_card(boundary, sectors=67108864)
        with self.assertRaisesRegex(ValueError, "missing SDHC"):
            check_dw_card(extended, sectors=67107840)
        with self.assertRaisesRegex(ValueError, "missing SDHC"):
            check_dw_card(full, gib=8)
        with self.assertRaisesRegex(ValueError, "missing SDHC"):
            check_dw_card(larger)
        provider = b"dma-pl330 20078000.dma-controller: Loaded driver for PL330"
        external = host + b"Using external DMA controller."
        dma = provider + full.replace(lines[1], external)
        check_dw_card(dma, dma=True)
        with self.assertRaises(ValueError):
            check_dw_card(dma)
        for bad in (full, dma.replace(provider, b""), dma.replace(provider, b"") + provider,
                    dma + lines[1], dma + host + b"Failed to get external DMA channel.",
                    dma + host + b"Can't prepare slave sg.", dma + host + b"Failed to config edmac."):
            with self.assertRaises(ValueError):
                check_dw_card(bad, dma=True)
        for marker in card:
            with self.assertRaises(ValueError):
                check_dw_card(full.replace(marker, b""))
        for bad in (full.replace(b"1234 found", b"4321 found"), full + b"SDHCI controller on PCI",
                    full.replace(card[-2], b"") + card[-2], full + b"I/O error, dev mmcblk0",
                    full + b"Kernel panic", full.replace(b"10214000.mmc/", b"10218000.mmc/")):
            with self.assertRaises(ValueError):
                check_dw_card(bad)
        for marker in lines:
            with self.assertRaises(ValueError):
                check_empty_slot(log.replace(marker, b""))
        for bad in (log + lines[2], b"".join(reversed(lines)), log + host + b"Timeout resetting block",
                    log + b"mmcblk0", log + b"mmc_host mmc1:", log + b"1021c000.mmc",
                    log + b"WARNING: drivers/mmc/host/dw_mmc.c", log.replace(b"GPIO", b"CD")):
            with self.assertRaises(ValueError):
                check_empty_slot(bad)

    def test_missing_card_wait(self):
        delay = struct.pack("<II", 0, 100000000)
        read = Mock(return_value=delay)
        stop = Mock(return_value=2)
        regs = Mock(side_effect=[(3, 0), (0,)] * 100)
        check_sd_wait(1, read, stop, regs)
        self.assertEqual([call.args for call in stop.call_args_list], [(1,), (2,)] * 100)
        self.assertEqual([call.args for call in read.call_args_list], [(3, 8)] * 100)
        for data, remain, result in ((bytes(8), 0, 0), (delay, 1, 0), (delay, 0, 1)):
            with self.assertRaisesRegex(ValueError, "SD enumeration"):
                check_sd_wait(1, Mock(return_value=data), stop, Mock(side_effect=[(3, remain), (result,)]))

    def test_handler_alone_does_not_prove_a_live_controller(self):
        for remap, count, mask in ((True, 288, 1), (False, 1020, 255)):
            check_gic(remap, count, mask)
            for wrong in ((count, 0), (32, mask), (count, mask ^ 254)):
                with self.assertRaises(ValueError):
                    check_gic(remap, *wrong)
            with self.assertRaises(ValueError):
                check_gic(not remap, count, mask)


class MemblockTest(unittest.TestCase):
    def test_rockchip_reservations_and_final_size(self):
        # A packed minimal v17 tree with an empty root and reserve map.
        header = struct.pack(">10I", 0xd00dfeed, 72, 56, 72, 40, 17, 16, 0, 0, 16)
        tree = header + bytes(16) + struct.pack(">4I", 1, 0, 2, 9)
        r2, base = 0x65600000, 0x65bf0000
        data, span = rockchip_fdt(tree, len(tree), r2, base, 8192)
        self.assertEqual((span, len(data)), (4096, 4224))
        self.assertEqual(struct.unpack_from(">4I", data, 4), (4224, 88, 104, 40))
        self.assertEqual(struct.unpack_from(">6Q", data, 40), (r2, 4096, base, 8192, 0, 0))
        self.assertEqual(data[88:104], tree[56:])
        # Sizing uses the tree before the two /chosen properties were added.
        boundary = bytearray(tree.ljust(4096, b"\0"))
        struct.pack_into(">I", boundary, 4, len(boundary))
        struct.pack_into(">I", boundary, 32, len(boundary) - len(tree))
        for prior, expected in ((4016, 4096), (4017, 8192)):
            _, reserved = rockchip_fdt(boundary, prior, r2, base, 8192)
            self.assertEqual(reserved, expected)
        with self.assertRaisesRegex(ValueError, "overlaps"):
            rockchip_fdt(tree, len(tree), r2, r2 + span, 8192)
        for invalid in (tree[:-1], data, tree[:40] + bytes([1]) + tree[41:]):
            with self.assertRaisesRegex(ValueError, "packed FDT"):
                rockchip_fdt(invalid, len(tree), r2, base, 8192)

    def test_fragmented_reservations_in_same_page(self):
        regions = [(0x1000, 0x1030, 32), (0x10ff, 0x2000, 32), (0x3000, 0x3001, 0)]
        self.assertEqual(page_set(regions), {1, 3})

    def test_counts_total_and_overlaps(self):
        def read(address, size):
            return table[address]

        table = {0: struct.pack("<5I", 2, 128, 32, 0xc0000000, 0),
                 0xc0000000: struct.pack("<3I", 0x1000, 16, 0),
                 0xc000000c: struct.pack("<3I", 0x1010, 16, 32)}
        self.assertEqual(len(regions(read, 0)), 2)
        for start, length in ((0x1008, 16), (0x1010, 8)):
            table[0xc000000c] = struct.pack("<3I", start, length, 32)
            with self.assertRaises(ValueError):
                regions(read, 0)


@unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires ARM hardware build and QEMU")
class EarlyBootTest(unittest.TestCase):
    def test_rockchip_fixups(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), rockchip_fixups=True)
        log = output.getvalue()
        self.assertEqual(log.count("Rockchip memreserve:"), 2)
        self.assertIn("Rockchip memreserve: FDT=0x65600000+", log)
        self.assertIn("Rockchip memreserve: FDT=0x65400000+", log)
        self.assertEqual(log.count("Pre-IRQ managed="), 2)
        self.assertEqual(log.count("XBC nodes=5, bytes=103"), 2)
        self.assertEqual(log.count("XBC nodes=0, bytes=0"), 1)

    @unittest.skipUnless(os.getenv("STOCK_DTB"), "requires stock DTB, clang and lld")
    def test_external_pid1(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), pid1=True, full_stock=Path(os.environ["STOCK_DTB"]))
        self.assertIn("maxcpus=4, possible=present=online=1", output.getvalue())
        self.assertIn("/init entered ARM user mode, getpid()=1", output.getvalue())

    @unittest.skipUnless(os.getenv("STOCK_DTB") and os.getenv("EARLY_QEMU_PRODUCT"),
                         "requires stock DTB and ARM product")
    def test_diskless_android_init(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), full_stock=Path(os.environ["STOCK_DTB"]),
                  product=Path(os.environ["EARLY_QEMU_PRODUCT"]))
        self.assertIn("8 successful mounts", output.getvalue())
        self.assertIn("No boot partition UUID match", output.getvalue())

    @unittest.skipUnless(os.getenv("STOCK_DTB") and os.getenv("EARLY_QEMU_PRODUCT"),
                         "requires stock DTB, ARM product, sfdisk and mkfs.ext4")
    def test_synthetic_android_sd(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), full_stock=Path(os.environ["STOCK_DTB"]),
                  product=Path(os.environ["EARLY_QEMU_PRODUCT"]), synthetic_sd=True)
        self.assertEqual(output.getvalue().count("8 successful mounts"), 2)
        self.assertIn("Mounted synthetic /metadata rw and /system ro", output.getvalue())
        self.assertIn("Wrong boot UUID rejected", output.getvalue())

    def test_temporary_rng_tree(self):
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        original = src.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "guest.dtb"
            shutil.copyfile(src, tree)
            virt_rng_tree(tree)
            node = "/virtio_mmio@a000000"
            compatible = subprocess.check_output(["fdtget", "-ts", tree, node, "compatible"])
            self.assertEqual(compatible.strip(), b"virtio,mmio")
            self.assertEqual(src.read_bytes(), original)

    def test_temporary_psci_topology(self):
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        original = src.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "guest.dtb"
            shutil.copyfile(src, tree)
            virt_psci_tree(tree)
            nodes = subprocess.check_output(["fdtget", "-l", tree, "/cpus"]).split()
            self.assertEqual(set(nodes), {b"cpu@0", b"cpu@1"})
            for index in (0, 1):
                node = f"/cpus/cpu@{index}"
                self.assertEqual(int(subprocess.check_output(["fdtget", tree, node, "reg"])), index)
                method = subprocess.check_output(["fdtget", "-ts", tree, node, "enable-method"])
                self.assertEqual(method.strip(), b"psci")
            conduit = subprocess.check_output(["fdtget", "-ts", tree, "/psci", "method"])
            self.assertEqual(conduit.strip(), b"hvc")
            self.assertEqual(src.read_bytes(), original)

    def test_temporary_scheduler_timer(self):
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        original = src.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "guest.dtb"
            shutil.copyfile(src, tree)

            def enabled(i):
                node = f"/timer@{0x20044000 + i * 0x20:x}"
                status = subprocess.check_output(["fdtget", "-ts", "-d", "okay", tree, node, "status"])
                return status.strip() == b"okay"

            self.assertEqual(list(map(enabled, range(6))), [True, True] + [False] * 4)
            virt_sched_clock(tree)
            self.assertEqual(list(map(enabled, range(6))), [True] + [False] * 5)
            self.assertEqual(src.read_bytes(), original)
            with self.assertRaisesRegex(ValueError, "expected active"):
                virt_sched_clock(tree)

    def test_timer(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), timer=True)
        self.assertIn("CNTPCT:", output.getvalue())
        self.assertIn("ARM timer: 24000000 Hz, 240000 cycles, hwirq=30", output.getvalue())
        self.assertIn("CPU0 jiffies +1", output.getvalue())

    def test_virt_gic_and_unmapped_control(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), irq=True)
        self.assertEqual([x for x in output.getvalue().splitlines() if x.startswith("GIC ")], [
            "GIC unmapped control: IDs=1020 CPU0 mask=0xff, reached time_init",
            "GIC virt: IDs=288 CPU0 mask=0x1, reached time_init",
        ])

    def test_in_place_relocated_and_stale(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]))
        self.assertEqual([line for line in output.getvalue().splitlines() if line.startswith("FDT")], [
            "FDT initrd=0x65bf0000, reserved=0x65bf0000+1261568, XBC nodes=5, bytes=103",
            "FDT initrd=0x655f3000, reserved=0x655f3000+1261568, XBC nodes=5, bytes=103",
            "FDT initrd=0x65bf0000, reserved=0x62000000+8388608, XBC nodes=0, bytes=0",
        ])

    @unittest.skipUnless(os.getenv("STOCK_DTB"), "requires stock DTB")
    def test_memblock_profiles(self):
        for mib, stock, nomap in ((512, None, 0), (1024, Path(os.environ["STOCK_DTB"]), 32768)):
            with self.subTest(mib=mib), redirect_stdout(io.StringIO()) as output:
                early(Path(os.environ["EARLY_QEMU_BUILD"]), memory=not stock, full_stock=stock)
                lines = output.getvalue().splitlines()
                for prefix in ("post-XBC", "pre-IRQ"):
                    values = [line for line in lines if line.startswith(prefix)]
                    self.assertEqual(len(values), 2)
                    self.assertEqual(values[0], values[1])
                    self.assertIn(f"RAM={mib}MiB no-map={nomap}KiB", values[0])
