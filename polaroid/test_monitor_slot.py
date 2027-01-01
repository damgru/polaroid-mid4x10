"""Private slot test boundaries and optional board boot evidence."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from unittest.mock import patch

from monitor_slot import (check_animation, check_dual_monitor, health_modules, prepare, radio_modules, slot_observed, verify_h5,
                          verify_slot_boot)
from qemu_early import check_sd_medium, check_vm_display, check_vm_rng, early, guest_modules, virt_psci_tree
from qemu_handoff import check_rng_transfer
from ram import secure_guest, system_disk
from ram.rockchip_boot import verify_handoff


class SlotTest(unittest.TestCase):
    def test_wakeup_policy_compiler_warning(self):
        compile_line = b"init: Compiling SELinux policy\n"
        warning = (b'init: /system/bin/secilc: WARNING: linker: Warning: failed to find generated '
                   b'linker configuration from "/linkerconfig/ld.config.txt"\n')
        with patch("monitor_slot.verify"):
            # Only the exact compiler warning may pass the warning check.
            with self.assertRaisesRegex(ValueError, "expected one virtual SD card"):
                verify_slot_boot(compile_line + warning, b"", wakeup_stats=True)
            for log, enabled in ((compile_line + warning, False), (warning, True),
                                 (compile_line + warning * 2, True),
                                 (compile_line + warning.replace(b"secilc", b"init"), True)):
                with self.assertRaisesRegex(ValueError, "unexpected board initialization warning"):
                    verify_slot_boot(log, b"", wakeup_stats=enabled)

    def test_post_desktop_chromium_is_not_a_board_warning(self):
        desktop = b"MID4X10-window-end\r\n"
        app = (b"12-21 07:47:40.269745 10047  2682  2727 W chromium: "
               b"[WARNING:net/dns/dns_config_service_android.cc:69] Failed to read DnsConfig.\r\n")
        kernel = b"[ 1803.001000] WARNING: CPU: 1 PID: 120 at drivers/test.c:12\n"
        with patch("monitor_slot.verify"):
            with self.assertRaisesRegex(ValueError, "expected one virtual SD card"):
                verify_slot_boot(desktop + app, b"")
            for bad in (app + desktop, desktop + kernel, desktop + app + kernel,
                        desktop + app.rstrip() + kernel, desktop + app.replace(b"W chromium", b"E chromium"),
                        desktop + app.replace(b"10047", b"1000"), desktop + app.replace(b".cc:", b".c:")):
                with self.assertRaisesRegex(ValueError, "unexpected board initialization warning"):
                    verify_slot_boot(bad, b"")

    def test_kernel_sd_handoff(self):
        args = "rdinit=/init storagemedia=sd loader.timestamp=test"
        line = b"[    0.000000] Kernel command line: " + args.encode() + b"\r\n"
        check_sd_medium(args + "\n", line)
        for bad in ("", "storagemedia=emmc", "storagemedia=sd storagemedia=emmc",
                    "storagemedia=sd storagemedia=sd", "storagemedia storagemedia=sd",
                    "-- storagemedia=sd"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "SD medium"):
                check_sd_medium(bad)
        for log in (b"", line * 2, line.replace(b"=sd", b"=emmc"), line.replace(b"rdinit=/init", b"")):
            with self.subTest(log=log), self.assertRaisesRegex(ValueError, "kernel command line"):
                check_sd_medium(args, log)

    def test_h5_requires_radio_and_ordered_exchange(self):
        with self.assertRaisesRegex(ValueError, "client requires --qemu-vq0"):
            early(Path("unused"), qemu_h5_client=Path("unused"))
        with self.assertRaisesRegex(ValueError, "requires --qemu-radio"):
            early(Path("unused"), qemu_h5=Path("unused"))
        events = (b"Loaded kernel module /lib/modules/hci_uart.ko",
                  b"Loaded kernel module /lib/modules/mid4x10_h5_test.ko", b"Switching root",
                  b"MID4X10: H5 SYNC and CONFIG verified", b"started service 'surfaceflinger' has pid 341")
        log = b"\n".join(events)
        verify_h5(log)
        with self.assertRaisesRegex(ValueError, "VQ0"):
            verify_h5(log, vq0=True)
        reset = b"MID4X10: H5 VQ0 ROM 0 verified (88 fragments, 22071 bytes), HCI reset observed"
        exchange = (b"Bluetooth: hci0: RTL: rom_version status=0 version=0",
                    b"Bluetooth: hci0: RTL: loading rtl_bt/rtl8723bs_fw.bin",
                    b"Bluetooth: hci0: RTL: loading rtl_bt/rtl8723bs_config.bin",
                    b"Bluetooth: hci0: RTL: cfg_sz 67, total sz 22071", reset)
        trace = b"\n".join((*events[:4], *exchange, events[4]))
        verify_h5(trace, vq0=True)
        second = (trace.replace(b"version=0", b"version=1").replace(b"ROM 0", b"ROM 1")
                  .replace(b"88 fragments", b"96 fragments").replace(b"22071", b"24087"))
        verify_h5(second, vq0=True, rom=1)
        for log, rom in ((second, 0), (trace, 1), (second + reset, 1), (trace, 2),
                         (second.replace(b"96 fragments", b"88 fragments"), 1)):
            with self.assertRaisesRegex(ValueError, "VQ0"):
                verify_h5(log, vq0=True, rom=rom)
        with self.assertRaisesRegex(ValueError, "ROM 1 requires"):
            early(Path("unused"), qemu_rom=1)
        with self.assertRaisesRegex(ValueError, "unexpected VQ0"):
            verify_h5(trace)
        for bad in (trace.replace(b"22071", b"22070"), reset + log, log + reset, trace + reset,
                    trace + b"VQ0 mismatch", trace.replace(exchange[1], b""),
                    trace.replace(exchange[0], b"") + exchange[0]):
            with self.assertRaisesRegex(ValueError, "VQ0"):
                verify_h5(bad, vq0=True)
        with self.assertRaisesRegex(ValueError, "VQ0 requires"):
            early(Path("unused"), qemu_vq0=True)
        for bad in [log.replace(event, b"") for event in events] + [
                log + events[3], events[3] + log.replace(events[3], b"")]:
            with self.assertRaisesRegex(ValueError, "H5 negotiation"):
                verify_h5(bad)

    @unittest.skipUnless(os.getenv("H5_VQ0_LOG"), "requires private H5 VQ0 guest log")
    def test_vq0_guest(self):
        log = Path(os.environ["H5_VQ0_LOG"]).read_bytes()
        verify_h5(log, vq0=True)
        system_disk.verify_radio(log)

    @unittest.skipUnless(os.getenv("H5_ROM1_LOG"), "requires private H5 ROM 1 guest log")
    def test_vq0_rom1_guest(self):
        log = Path(os.environ["H5_ROM1_LOG"]).read_bytes()
        verify_h5(log, vq0=True, rom=1)
        system_disk.verify_radio(log)
        with self.assertRaisesRegex(ValueError, "VQ0"):
            verify_h5(log, vq0=True)

    @unittest.skipUnless(os.getenv("H5_SLOT_LOG"), "requires private H5 guest log")
    def test_h5_guest(self):
        log = Path(os.environ["H5_SLOT_LOG"]).read_bytes()
        verify_h5(log)
        system_disk.verify_radio(log)

    def test_radio_requires_monitor(self):
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor"):
            early(Path("."), qemu_radio=Path("."))

    @unittest.skipUnless(os.getenv("RADIO_PRIVATE") and os.getenv("RADIO_KERNEL"), "requires radio staging")
    def test_radio_metadata(self):
        build, folder = (Path(os.environ[key]) for key in ("RADIO_KERNEL", "RADIO_PRIVATE"))
        entries = radio_modules(build, folder)
        path, mode, data = next(e for e in entries if e[0].endswith("/r8723bs.ko"))
        for old, new, error in ((b"dB723", b"d0000", "SDIO alias"),
                                (b"vermagic=", b"invalidx=", "wrong ARM"),
                                (b"\x7fELF", b"XXXX", "wrong ARM")):
            with self.subTest(error=error), patch("monitor_slot.system_disk.input_modules",
                    return_value=[(path, mode, data.replace(old, new))]), self.assertRaisesRegex(ValueError, error):
                radio_modules(build, folder)

    @unittest.skipUnless(all(os.getenv(k) for k in ("RADIO_PRIVATE", "RADIO_KERNEL", "H5_TEST_MODULE")),
                         "requires board radio inputs and matching virtual H5 controller")
    def test_h5_matches_board_drivers(self):
        from board_sd import board_modules
        build, folder, h5 = (Path(os.environ[k]) for k in ("RADIO_KERNEL", "RADIO_PRIVATE", "H5_TEST_MODULE"))
        board = {p: data for p, _, data in board_modules(build, None, folder) if p.endswith(".ko")}
        guest = {p: data for p, _, data in radio_modules(build, folder, h5=h5) if p.endswith(".ko")}
        self.assertEqual(len(board), 6)
        self.assertEqual(guest.keys() - board.keys(), {"lib/modules/mid4x10_h5_test.ko",
                                                      "lib/modules/mid4x10_radio_test.ko"})
        for name, data in board.items():
            self.assertTrue(data == guest[name], name)
        for name, data in guest.items():
            self.assertFalse(b".debug_info" in data, name)

    def test_trace_requires_slot(self):
        with self.assertRaisesRegex(ValueError, "relocated slot"):
            secure_guest.boot(Path("."), None, None, None, "", trace_rng=True)

    @unittest.skipUnless(all(os.getenv(k) for k in ("RADIO_KERNEL", "RADIO_PRIVATE", "SLOT_RNG")),
                         "requires private combined staging")
    def test_radio_with_rng(self):
        build, folder, rng = (Path(os.environ[k]) for k in ("RADIO_KERNEL", "RADIO_PRIVATE", "SLOT_RNG"))
        entries = guest_modules(build, rng=rng, radio=folder)
        files = {path: data for path, _, data in entries}
        self.assertEqual(len(files), len(entries))
        self.assertEqual(files["lib/modules/modules.load"].splitlines(),
                         [b"virtio-rng.ko", b"mid4x10_gpio.ko", b"hci_uart.ko", b"r8723bs.ko",
                          b"mid4x10_radio_test.ko"])
        self.assertIn(b"virtio-rng.ko: rng-core.ko", files["lib/modules/modules.dep"])
        self.assertIn(b"r8723bs.ko: libarc4.ko", files["lib/modules/modules.dep"])

    @unittest.skipUnless(os.getenv("SLOT_RADIO_RNG_LOGS"), "requires private combined SD guest logs")
    def test_combined_log(self):
        logs = Path(os.environ["SLOT_RADIO_RNG_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        verify_slot_boot(normal, (logs / "secure.log").read_bytes())
        system_disk.verify_radio(normal)
        check_vm_rng(normal)
        check_rng_transfer((logs / "rng.trace").read_bytes())
        with self.assertRaises(ValueError):
            check_vm_rng(normal + b"prng_seeder: Hanging forever")

    @unittest.skipUnless(os.getenv("H5_CLIENT_LOGS"), "requires private H5 Android boot logs")
    def test_h5_android(self):
        from check_hci_vm import check_h5_client
        for rom, path in enumerate(os.environ["H5_CLIENT_LOGS"].split(os.pathsep)):
            logs = Path(path)
            normal = (logs / "normal.log").read_bytes()
            secure = (logs / "secure.log").read_bytes()
            verify_slot_boot(normal, secure, h5_client=True)
            verify_handoff(normal, split=True, ram_base=0x60000000, logo=True)
            system_disk.verify_radio(normal)
            check_vm_rng(normal)
            check_rng_transfer((logs / "rng.trace").read_bytes())
            verify_h5(normal, vq0=True, rom=rom)
            check_h5_client(normal)
            check_vm_display(normal)
            for bad in (normal + b"WARNING: bad device tree", normal.replace(b"vkms.ko", b"other.ko"),
                        normal + b"init: Service 'vendor.graphics.allocator' (pid 316) exited with status 1"):
                with self.assertRaises(ValueError):
                    verify_slot_boot(bad, secure, h5_client=True)

    def test_animation(self):
        with self.assertRaisesRegex(ValueError, "low-rate animation"):
            early(Path("unused"), qemu_low_rate=True)
        self.assertIn(b"BootAnimation:D", secure_guest.BRIGHTNESS)
        start = b"init: ... started service 'bootanim' has pid 123\r\n"
        play = (b"D/BootAnimation(  123): Playing files = /system/media/bootanimation.zip/pulse, "
                b"Requested repeat = 0, playUntilComplete = false\r\n")
        check_animation(start + play * 2)
        for log in (play, play + start, start * 2 + play, start + play.replace(b"123", b"124"),
                    start + play.replace(b"pulse", b"part0")):
            with self.assertRaises(ValueError):
                check_animation(log)

    @unittest.skipUnless(os.getenv("SD_USB_LOG"), "requires SD monitor USB log")
    def test_usb_trace(self):
        from monitor_slot import check_usb
        check_usb(Path(os.environ["SD_USB_LOG"]).read_bytes())

    @unittest.skipUnless(os.getenv("DW_USB_BUILD") and os.getenv("DW_USB_POWER"), "needs the DW kernel and power fixture")
    def test_dw_usb_modules(self):
        build = Path(os.environ["DW_USB_BUILD"])
        power = Path(os.environ["DW_USB_POWER"])
        for usb in (False, True):
            entries = guest_modules(build, health=power, usb=usb)
            files = {path: data for path, _, data in entries}
            self.assertEqual(len(entries), len(files))
            self.assertEqual(list(files)[:2], ["lib", "lib/modules"])
            names = (["dummy_hcd.ko"] if usb else []) + [power.name]
            self.assertEqual(files["lib/modules/modules.load"].decode().splitlines(), names)
            self.assertEqual(files["lib/modules/modules.dep"].decode().splitlines(), [n + ":" for n in names])
            self.assertEqual(files["lib/modules/" + power.name], power.read_bytes())
            self.assertEqual("lib/modules/dummy_hcd.ko" in files, usb)
            if usb:
                self.assertEqual(files["lib/modules/dummy_hcd.ko"],
                                 (build / "drivers/usb/gadget/udc/dummy_hcd.ko").read_bytes())

    def test_usb_stop(self):
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor-health"):
            early(Path("unused"), qemu_monitor_usb=True)
        surface = b"init: ... started service 'surfaceflinger' has pid 22\n"
        with self.assertRaisesRegex(ValueError, "DW USB requires --dw-desktop"):
            early(Path("unused"), dw_monitor_qemu=Path("qemu"), qemu_monitor_usb=True)
        state = b"MID4X10-usb=adb,running,1\r\n"
        for log, done in ((surface, False), (surface + state[:-1], False), (surface + state, True),
                          (state, False), (surface + b"Kernel panic", True)):
            self.assertEqual(slot_observed(log, h5_client=False, framework=False, usb=True), done)

    def test_media_continuity(self):
        from monitor_slot import check_media_continuity, check_media_process
        start = b"I/am_proc_start( 504): [0,1293,10093,com.android.providers.media.module,bound-service,service]\n"
        bound = b"I/am_proc_bound( 504): [0,1293,com.android.providers.media.module]\n"
        done = b"I/UserController( 504): Finished processing BOOT_COMPLETED for u0\n"
        log = start + bound + done
        failed = log + b"Failed to mount volume VolumeInfo{emulated;0}"
        check_media_process(failed)
        with self.assertRaisesRegex(ValueError, "storage session failure"):
            check_media_continuity(failed)
        check_media_continuity(log.replace(b"\n", b"\r\n"))
        for bad in (start + done, start + done + bound, log + start, log + bound, start + bound,
                    start + bound.replace(b"1293", b"1212") + done, start + bound + done.replace(b"504", b"505"),
                    log + b"I/am_proc_died( 504): [0,1293,com.android.providers.media.module,-700,0]\n",
                    log + b"ANR in com.android.providers.media.module",
                    log + b"Failed to mount volume VolumeInfo{emulated;0}",
                    log + b"Failed to start session: [SessionId: emulated;0",
                    log + b"Failed to notify volume state changed to the Storage Service"):
            with self.assertRaises(ValueError):
                check_media_continuity(bad)

    def test_media_compilation_requires_vm_desktop(self):
        from tee_image import stage
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor-desktop"):
            early(Path("unused"), qemu_media_speed=True)
        for args in (dict(vm_runtime=True), dict(preopt=True)):
            with self.assertRaisesRegex(ValueError, "requires VM runtime and preopt"):
                stage(None, None, None, None, vm_media_speed=True, **args)

    def test_single_queue_sd_desktop(self):
        from monitor_slot import check_single_queue
        from tee_image import single_broadcast_queue, stage
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor-desktop"):
            early(Path("unused"), qemu_single_queue=True)
        with self.assertRaisesRegex(ValueError, "requires VM runtime"):
            stage(None, None, None, None, vm_single_queue=True)
        base = b"ro.config.low_ram=true\n"
        key = b"activity_manager_native_boot.bcast_max_running_process_queues"
        self.assertEqual(single_broadcast_queue(base), base + b"\npersist.sys." + key + b"=1\n")
        for prefix in (b"persist.sys.", b"persist.device_config."):
            with self.assertRaisesRegex(ValueError, "existing broadcast"):
                single_broadcast_queue(base + prefix + key + b"=2\n")
        line = b"    bcast_max_running_process_queues=1 \r\n"
        check_single_queue(b"grep " + line + line * 2)
        for bad in (b"", line, line * 3, line + line.replace(b"=1", b"=2"), b"echo " + line + line):
            with self.assertRaisesRegex(ValueError, "broadcast queue"):
                check_single_queue(bad)

    def test_compact_sd_heap(self):
        from monitor_slot import check_compact_heap
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor-desktop"):
            early(Path("unused"), qemu_compact_heap=True)
        line = b"MID4X10-heap=512k,8m,0.75\r\n"
        check_compact_heap(b"shell echo " + line + line)
        for bad in (b"", b"echo " + line, line + line, line.replace(b"8m", b"32m"), b"MID4X10-heap=,,\n"):
            with self.assertRaisesRegex(ValueError, "ART heap"):
                check_compact_heap(bad)

    def test_desktop_stop(self):
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor-health"):
            early(Path("unused"), qemu_monitor_desktop=True)
        surface = b"init: ... started service 'surfaceflinger' has pid 22\n"
        for marker, done in ((b"battery-end", False), (b"battery-error", True), (b"window-start", False),
                             (b"window-end", True), (b"window-error", True)):
            log = surface + b"MID4X10-" + marker + b"\r\n"
            self.assertEqual(slot_observed(log, h5_client=False, framework=True, health=True, desktop=True), done)

    def test_dw_desktop_cli_requirements(self):
        script = Path(__file__).with_name("qemu_early.py")
        help_text = subprocess.run([os.environ.get("PYTHON", "python3"), str(script), "--help"],
                                   check=True, capture_output=True, text=True).stdout
        self.assertIn("--dw-desktop POWER_TEST_KO", help_text)
        self.assertIn("simulated Health and Launcher3", help_text)

        with self.assertRaisesRegex(ValueError, "DW desktop requires --dw-vm-runtime"):
            early(Path("unused"), dw_desktop=Path("mid4x10_power_test.ko"))
        with self.assertRaisesRegex(ValueError, "DW desktop requires --dw-vm-runtime"):
            early(Path("unused"), dw_desktop=Path("mid4x10_power_test.ko"), dw_vm_runtime=True,
                  qemu_monitor_health=Path("health.ko"))
        with self.assertRaisesRegex(ValueError, "DW desktop requires --dw-vm-runtime"):
            early(Path("unused"), dw_desktop=Path("mid4x10_power_test.ko"), dw_vm_runtime=True,
                  qemu_monitor_desktop=True)
        with self.assertRaisesRegex(ValueError, "DW VM runtime requires --dw-brightness"):
            early(Path("unused"), dw_vm_runtime=True)
        with self.assertRaisesRegex(ValueError, "brightness sweep requires --dw-backlight"):
            early(Path("unused"), dw_vm_runtime=True, dw_brightness=True, dw_lvds_mesa=Path("mesa"))

    def test_pmic_desktop_requirements(self):
        for kwargs in ({}, {"dw_lvds": True}, {"dw_desktop": Path("unused")}):
            with self.assertRaisesRegex(ValueError, "PMIC state requires"):
                early(Path("unused"), dw_pmic_state="charge", **kwargs)
        with self.assertRaisesRegex(ValueError, "requires a bus"):
            guest_modules(Path("unused"), pmic_state="discharge")
        with self.assertRaisesRegex(ValueError, "expected virtual"):
            guest_modules(Path("unused"), health=Path("mid4x10_power_test.ko"), pmic_state="charge")

    @unittest.skipUnless(os.getenv("DW_PMIC_BUILD") and os.getenv("DW_PMIC_BUS"), "needs ARM bus and monitor")
    def test_pmic_desktop_modules(self):
        build, bus = Path(os.environ["DW_PMIC_BUILD"]), Path(os.environ["DW_PMIC_BUS"])
        for usb in (False, True):
            for state in ("charge", "discharge"):
                entries = guest_modules(build, health=bus, usb=usb, pmic_state=state)
                files = {path: data for path, _, data in entries}
                self.assertEqual(len(entries), len(files))
                self.assertNotIn("lib/modules/mid4x10_power_test.ko", files)
                names = ([b"dummy_hcd.ko"] if usb else []) + [b"mid4x10_bus_test.ko", b"mid4x10_power.ko"]
                self.assertEqual(files["lib/modules/modules.load"].splitlines(), names)
                self.assertEqual(files["lib/modules/modules.dep"].splitlines(), [n + b":" for n in names])
                self.assertEqual(files["lib/modules/modules.options"],
                                 b"options mid4x10_bus_test discharge=1\n" if state == "discharge" else b"")
                for name in names[-2:]:
                    expected = subprocess.check_output(["llvm-objcopy", "--strip-debug",
                                                        bus.with_name(name.decode()), "-"])
                    self.assertTrue(files["lib/modules/" + name.decode()] == expected)

    def test_health_stop(self):
        with self.assertRaisesRegex(ValueError, "Health needs"):
            early(Path("unused"), qemu_monitor_health=Path("unused"))
        with self.assertRaisesRegex(ValueError, "simulated power"):
            health_modules(Path("unused"), Path("mid4x10_power.ko"))
        start = b"init: ... started service 'surfaceflinger' has pid 315\r\n"
        for marker, done in ((b"echo MID4X10-battery-end\n", False), (b"MID4X10-battery-end", False),
                             (b"MID4X10-battery-end\r\n", True), (b"MID4X10-battery-error\n", True)):
            self.assertEqual(slot_observed(start + marker, h5_client=False, framework=True, health=True), done)

    def test_lvds_stop(self):
        for options in (dict(dw_lvds=True), dict(dw_backlight=True), dict(dw_lvds_mesa=Path("drivers")),
                        dict(dw_lvds_gralloc=Path("allocator"))):
            with self.assertRaisesRegex(ValueError, "LVDS|--dw-lvds"):
                early(Path("unused"), **options)
        launch = b"init: ... started service 'surfaceflinger' has pid 315\n"
        end = b"MID4X10-panel-end\r\n"
        for text, done in ((launch, False), (end, False), (launch + b"echo " + end, False),
                           (launch + end, True), (launch + b"init: Service 'surfaceflinger' (pid 315)", True)):
            self.assertEqual(slot_observed(text, h5_client=False, framework=False, lvds=True), done)

    def test_brightness_runtime(self):
        from tee_image import stage
        for options in ({}, dict(dw_brightness=True), dict(dw_lvds_mesa=Path("mesa"))):
            with self.assertRaisesRegex(ValueError, "DW VM runtime"):
                early(Path("unused"), dw_vm_runtime=True, **options)
        with self.assertRaisesRegex(ValueError, "VM display backend"):
            stage(None, None, None, None, vm_runtime=True)
        with self.assertRaisesRegex(ValueError, "choose one VM display backend"):
            stage(None, None, None, None, graphics=True, lvds_mesa=True, vm_runtime=True)

    def test_brightness_stop(self):
        with self.assertRaisesRegex(ValueError, "--dw-backlight"):
            early(Path("unused"), dw_brightness=True)
        panel = b"init: ... started service 'surfaceflinger' has pid 315\nMID4X10-panel-end\n"
        end = b"MID4X10-brightness-end\r\n"
        kill = b"W/Watchdog( 1026): *** WATCHDOG KILLING SYSTEM PROCESS: Blocked in handler"
        for text, done in ((panel, False), (panel + b"echo " + end, False), (panel + end, True),
                           (panel + kill, False), (panel + kill + end, False),
                           (panel + b"*** GOODBYE!" + kill, False),
                           (panel + kill + b"\nW/Watchdog( 1026): *** GOODBYE!\r\n", True),
                           (panel + kill + b"init: Service 'zygote' (pid 312) received SIGKILL", True)):
            self.assertEqual(slot_observed(text, h5_client=False, framework=False, lvds=True,
                                           brightness=True), done)

    def test_dw_render_failures(self):
        from monitor_slot import check_lvds_renderer

        check_lvds_renderer(b"I/HWUI    ( 1357): started\n")
        for record in (b"F/HWUI    ( 1357): drawRenderNode called on a context with no surface!",
                       b"F/libc    ( 1357): Fatal signal 6 (SIGABRT) in tid 1380 (RenderThread)",
                       b'avc:  denied  { read write } for  comm="hwuiTask0" name="card0"',
                       b'avc: denied { open } for comm="RenderThread" name="renderD128"'):
            with self.assertRaises(ValueError):
                check_lvds_renderer(record + b"\r\nMID4X10-window-end\r\n")

    def test_lvds_present(self):
        from monitor_slot import check_lvds_present

        check_lvds_present(b"E/SurfaceFlinger(  335): present failed for display 1: NOT_VALIDATED (7)")
        for record in (b"E/SurfaceFlinger(  335): presentAndGetReleaseFences: "
                       b"present failed for display 0: NOT_VALIDATED (7)",
                       b"E/SurfaceFlinger(  348): presentAndGetReleaseFences: "
                       b"present failed for display 0: BAD_DISPLAY (2)",
                       b"present failed for display 0: UNKNOWN",
                       b"Prior frame still pending, skipping atomic commit",
                       b"Composite failed for pipeline LVDS-1",
                       b"E/drmhwc  (  318): ValidateStagedComposition: "
                       b"Previously validated composition was not presented"):
            with self.subTest(record=record), self.assertRaises(ValueError):
                check_lvds_present(record + b"\r\nMID4X10-window-end\r\n")

    @unittest.skipUnless(os.getenv("DW_PRESENT_LOGS"), "needs control and patched LVDS consoles")
    def test_lvds_present_until_unlock(self):
        from monitor_slot import check_lvds_present

        folder = Path(os.environ["DW_PRESENT_LOGS"])
        for name in ("control", "patched"):
            log = (folder / (name + ".log")).read_bytes()
            previous = -1
            for transition in (b"from=OFF, to=LOCKSCREEN", b"from=LOCKSCREEN, to=GONE"):
                marker = (b"FINISHED transition: TransitionStep(" + transition +
                          b", value=1.0, transitionState=FINISHED")
                self.assertEqual(log.count(marker), 1)
                end = log.index(marker)
                self.assertGreater(end, previous)
                previous = end
                if name == "patched":
                    check_lvds_present(log[:end])
                else:
                    self.assertIn(b"present failed for display 0: NOT_VALIDATED", log[:end])
                    self.assertIn(b"Previously validated composition was not presented", log[:end])

    def test_fallback_home(self):
        from monitor_slot import fallback_home_ms
        log = (b"I/boot_progress_ams_ready(  598): 320144\n"
               b"I/am_proc_start(  598): [0,1300,1000,com.android.settings,top-activity,"
               b"{com.android.settings/com.android.settings.FallbackHome}]\n"
               b"I/am_proc_bound(  598): [0,1300,com.android.settings]\n"
               b"I/wm_restart_activity(  598): [0,123,3,com.android.settings/.FallbackHome]\n"
               b"I/wm_on_top_resumed_gained_called( 1300): [123,com.android.settings.FallbackHome,resume]\n"
               b"I/wm_activity_launch_time(  598): [0,123,com.android.settings/.FallbackHome,43742]\n")
        self.assertEqual(fallback_home_ms(log.replace(b"\n", b"\r\n")), 43742)
        for key in (b"598", b"1300", b"123", b"wm_activity_launch_time", b"FallbackHome"):
            with self.assertRaises(ValueError):
                fallback_home_ms(log.replace(key, b"99", 1))
        for failure in (b"I/am_proc_died(  598): [0,1300,com.android.settings,0,5]\n",
                        b"F/HWUI    ( 1300): no surface\n"):
            with self.assertRaises(ValueError):
                fallback_home_ms(log.replace(b"I/wm_restart", failure + b"I/wm_restart"))

    @unittest.skipUnless(os.getenv("LVDS_FALLBACK_LOG"), "requires private first boot LVDS log")
    def test_lvds_fallback_log(self):
        from monitor_slot import fallback_home_ms
        from sd_panel import check_android_panel
        log = Path(os.environ["LVDS_FALLBACK_LOG"]).read_bytes()
        check_android_panel(log, backlight=True)
        self.assertGreater(fallback_home_ms(log), 0)

    @unittest.skipUnless(os.getenv("LVDS_EARLY_LOG"), "requires early focused DW LVDS control")
    def test_lvds_early_focus_with_present_errors(self):
        from check_pwm import check_sweep
        from monitor_slot import check_lvds_present, check_lvds_renderer
        from sd_panel import check_android_panel
        from tee_image import verify_desktop, verify_early_home

        log = Path(os.environ["LVDS_EARLY_LOG"]).read_bytes()
        check_android_panel(log, backlight=True)
        check_sweep(log, require_boot=True)
        check_lvds_renderer(log)
        verify_early_home(log)
        with self.assertRaisesRegex(ValueError, "rejected LVDS present"):
            check_lvds_present(log)
        with self.assertRaisesRegex(ValueError, "user 0 callback"):
            verify_desktop(log)

    @unittest.skipUnless(os.getenv("LVDS_FOCUS_CONTROL"), "requires both focused LVDS samples")
    def test_focused_desktop_still_rejects_bad_presents(self):
        from check_pwm import check_sweep
        from monitor_slot import check_lvds_present, check_lvds_renderer
        from sd_panel import check_android_panel
        from tee_image import verify_boot_completed, verify_desktop, verify_early_home

        folder = Path(os.environ["LVDS_FOCUS_CONTROL"])
        log = (folder / "guest.log").read_bytes()
        secure = (folder / "tee.log").read_bytes()
        verify_slot_boot(log, secure, dw_card=True)
        check_android_panel(log, backlight=True)
        check_sweep(log, require_boot=True)
        check_lvds_renderer(log)
        verify_boot_completed(log, secure)
        verify_early_home(log)
        verify_desktop(log)
        with self.assertRaisesRegex(ValueError, "rejected LVDS present"):
            check_lvds_present(log)

    @unittest.skipUnless(os.getenv("DW_DELAYED_PWM_LOGS"), "requires dual CPU LVDS and USB consoles")
    def test_delayed_pwm_after_focused_desktop(self):
        self.check_late_pwm("DW_DELAYED_PWM_LOGS", b"0.7519685")

    @unittest.skipUnless(os.getenv("DW_PENDING_PWM_LOGS"), "needs the asynchronous PWM trace")
    def test_late_pwm_despite_matching_screen_level(self):
        from monitor_slot import check_preload_setting, check_webview_warmup
        from tee_image import verify_first_user
        folder = Path(os.environ["DW_PENDING_PWM_LOGS"])
        log = (folder / "guest.log").read_bytes()
        server, _ = verify_first_user(log, (folder / "tee.log").read_bytes())
        check_preload_setting(log, stock=True)
        check_webview_warmup(log, server)
        self.assertIn(b"\nMID4X10-lock-check=ready\r\n", log)
        self.check_late_pwm("DW_PENDING_PWM_LOGS", b"0.5")

    def check_late_pwm(self, variable, reported):
        from check_pwm import check_sweep
        from monitor_slot import check_lvds_present, check_usb
        from tee_image import verify_boot_completed, verify_desktop, verify_early_home

        folder = Path(os.environ[variable])
        log = (folder / "guest.log").read_bytes()
        verify_boot_completed(log, (folder / "tee.log").read_bytes())
        verify_early_home(log)
        verify_desktop(log)
        check_lvds_present(log)
        check_usb(log)
        step = log.split(b"\nMID4X10-result=0.5\r\n", 1)[1]
        before, after = step.split(b"\nMID4X10-brightness-end\r\n", 1)
        self.assertIn(b"  mScreenBrightness=" + reported + b"\r\n", before)
        self.assertIn(b"MID4X10-PWM0 period=1856 duty=924 ctrl=11", after)
        with self.assertRaisesRegex(ValueError, "missing PWM0 response to 0[.]5"):
            check_sweep(log, require_boot=True)

    @unittest.skipUnless(os.getenv("DW_PHASE_LOGS"), "needs the single-CPU LVDS guest consoles")
    def test_lvds_complete_phase_run(self):
        from check_pwm import check_handoff, check_sweep
        from monitor_slot import check_lvds_present, check_lvds_renderer
        from sd_panel import check_android_panel
        from tee_image import verify_boot_completed, verify_desktop, verify_early_home

        folder = Path(os.environ["DW_PHASE_LOGS"])
        log = (folder / "guest.log").read_bytes()
        secure = (folder / "tee.log").read_bytes()
        verify_slot_boot(log, secure, dw_card=True)
        check_android_panel(log, backlight=True)
        check_handoff(log)
        check_sweep(log, require_boot=True)
        check_lvds_renderer(log)
        check_lvds_present(log)
        verify_boot_completed(log, secure)
        verify_early_home(log)
        verify_desktop(log)

    @unittest.skipUnless(os.getenv("DW_WEBVIEW_LOGS"), "needs the WindowContext failure control")
    def test_lvds_timeout_after_focus(self):
        from tee_image import verify_early_home

        log = (Path(os.environ["DW_WEBVIEW_LOGS"]) / "guest.log").read_bytes()
        before, after = log.split(b"\nMID4X10-early-window-end\r\n", 1)
        self.assertIn(b"\nMID4X10-lock-check=ready\r\n", before)
        verify_early_home(before + b"\nMID4X10-early-window-end\r\n")
        self.assertIn(b"android.window.WindowContext.finalize() timed out after 10 seconds", after)
        with self.assertRaisesRegex(ValueError, "desktop process exited|repeated start"):
            verify_early_home(log)

    def test_dw_preload_acknowledgement(self):
        from monitor_slot import check_preload_setting
        pms = b"I/boot_progress_pms_ready(  609): 276935\r\n"
        child = b"I/Zygote  (  313): Process 1176 created for webview_zygote\r\n"
        change = b"I/ZygoteProcess(  609): Changing app-zygote preload timeout to 90000 ms.\r\n"
        echo = b"cmd activity set-app-zygote-preload-timeout 90000\r\n"
        check_preload_setting(pms + echo + change + child, stock=False)
        check_preload_setting(pms + b"console:/ $ " + change + child, stock=False)
        with self.assertRaises(ValueError):
            check_preload_setting(pms + b"console:/ $ echo " + change + child, stock=False)
        check_preload_setting(pms + child, stock=True)
        for log in (pms + echo + child, pms + child + change, pms + change * 2 + child,
                    pms + change.replace(b"609", b"777") + child, change + pms + child,
                    pms + change.replace(b"90000", b"15000") + child):
            with self.assertRaises(ValueError):
                check_preload_setting(log, stock=False)
        for log in (pms + change + child, pms + echo + child):
            with self.assertRaises(ValueError):
                check_preload_setting(log, stock=True)

    def test_webview_warmup(self):
        from monitor_slot import check_webview_warmup
        child = b"I/Zygote  (  321): Process 321 created for webview_zygote\r\n"
        prefix = b"I/WebViewZygoteInit(  321): "
        start = prefix + b"Starting WebViewZygoteInit\r\n"
        begin = prefix + b"Beginning application preload for com.android.webview\r\n"
        done = prefix + b"Application preload done\r\n"
        unlock = b"I/uc_send_user_broadcast(  123): [0,android.intent.action.USER_UNLOCKED]\r\n"
        warm = child + start + begin + done
        check_webview_warmup(warm + unlock, b"123")
        check_webview_warmup(warm + b"console:/ $ " + unlock, b"123")
        with self.assertRaises(ValueError):
            check_webview_warmup(warm + b"console:/ $ echo " + unlock, b"123")
        for bad in (warm, child + warm + unlock, warm + unlock.replace(b"123", b"456"),
                    warm.replace(done, done.replace(b"321", b"456")) + unlock,
                    warm.replace(b"Process 321", b"Process 654") + unlock,
                    child + start + begin + unlock + done, warm.replace(begin, b"") + unlock,
                    warm + b"E/WebViewZygote(  123): WebView provider failed to preload\n" + unlock,
                    warm + b"W/WebViewZygote(  123): Retrying WebView zygote with a new child\n" + unlock):
            with self.assertRaises(ValueError):
                check_webview_warmup(bad, b"123")

    @unittest.skipUnless(os.getenv("DW_WEBVIEW_LOGS"), "needs guest and secure logs without override")
    def test_dw_webview_warmup(self):
        from monitor_slot import check_preload_setting, check_webview_warmup
        from tee_image import verify_first_user
        folder = Path(os.environ["DW_WEBVIEW_LOGS"])
        log = (folder / "guest.log").read_bytes()
        server, _ = verify_first_user(log, (folder / "tee.log").read_bytes())
        check_preload_setting(log, stock=True)
        check_webview_warmup(log, server)

    @unittest.skipUnless(os.getenv("DW_WEB_PAGE_LOGS"), "needs the single-CPU page probe consoles")
    def test_webview_page_after_boot(self):
        import re
        from check_pwm import check_sweep
        from check_webview_probe import passed
        from monitor_slot import check_lvds_present, check_preload_setting, check_webview_warmup
        from tee_image import verify_boot_completed, verify_desktop, verify_early_home, verify_first_user
        folder = Path(os.environ["DW_WEB_PAGE_LOGS"])
        log = (folder / "guest.log").read_bytes()
        secure = (folder / "tee.log").read_bytes()
        server, _ = verify_first_user(log, secure)
        check_preload_setting(log, stock=True)
        check_webview_warmup(log, server)
        verify_boot_completed(log, secure)
        verify_desktop(log)
        check_lvds_present(log)
        check_sweep(log, require_boot=True)
        # Keep the independent failure visible even though the page passed.
        with self.assertRaisesRegex(ValueError, "unverified surface for com.android.systemui"):
            verify_early_home(log)
        _, page = log.split(b"\nMID4X10-window-end\r\n")
        self.assertTrue(passed(page))
        renderer = re.search(rb"^I/am_proc_start\( *" + server + rb"\): \[0,(\d+),\d+,"
                             rb"(com\.android\.webview:sandboxed_process\d+:[^,\r\n]+),"
                             rb"bound-service,\{org\.mid4x10\.webprobe/", page, re.M)
        self.assertIsNotNone(renderer)
        bound = rb"^I/am_proc_bound\( *" + server + rb"\): \[0," + renderer[1] + b","
        self.assertRegex(page[renderer.end():], re.compile(bound + re.escape(renderer[2]) + rb"\]", re.M))

    def test_dw_preload_service_race(self):
        fixture = b"""
sleep() { :; }
service() {
    [ "$*" = "check activity" ] || exit 1
    if [ "$i" = 3 ]; then echo "Service activity: found"
    else echo "Service activity: not found"; fi
}
cmd() { echo "$i $*"; }
"""
        def run(script):
            return subprocess.check_output(["sh"], input=script + secure_guest.PRELOAD_TIMEOUT +
                                           b"echo next-probe\n", timeout=5)

        self.assertEqual(run(fixture), b"3 activity set-app-zygote-preload-timeout 90000\nnext-probe\n")
        self.assertEqual(run(fixture.replace(b"= 3", b"= 31")), b"next-probe\n")
        with self.assertRaisesRegex(ValueError, "requires --dw-desktop"):
            early(Path("unused"), dw_stock_preload=True)

    def test_lvds_expedited_stall(self):
        from monitor_slot import boot
        log = b"[ 2984.8] rcu: INFO: rcu_sched detected expedited stalls on CPUs/tasks:\r\n"
        with tempfile.TemporaryDirectory() as tmp, patch("monitor_slot.subprocess.check_output", return_value=""), \
                patch("ram.secure_guest.boot", return_value=(log, b"")), \
                patch("monitor_slot.verify_slot_boot") as verify:
            root = Path(tmp)
            tree = root / "sd.dtb"
            tree.touch()
            with self.assertRaisesRegex(ValueError, "RCU stall"):
                boot(root, root, root, None, tree, 0x65600000, 0x65bf0000, b"ramdisk",
                     lvds=True, desktop=True)
            verify.assert_not_called()

    def test_video_budget(self):
        from unittest.mock import Mock
        from tee_webvideo import Video, START

        ready = (b"started service 'surfaceflinger' has pid 4\n"
                 b"I/boot_progress_ams_ready(  598): 12345\n"
                 b"MID4X10-brightness-end\n"
                 b"I/UserController(  598): Finished processing BOOT_COMPLETED for u0\n"
                 b"MID4X10-window-end\n")

        def run(times, logs):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "secure.log").touch()
                shared = Mock(dual=False, quad=False)
                def poll():
                    if logs:
                        (root / "normal.log").write_bytes(logs.pop(0))
                    return None
                shared.vm.poll.side_effect = poll
                with patch("ram.rockchip_boot.memory_base"), patch("ram.rockchip_boot.verify_handoff"), \
                        patch("ram.secure_guest.early_home_server", return_value=b"598"), \
                        patch("tee_image.verify_desktop"), patch("ram.secure_guest.time.sleep"), \
                        patch("ram.secure_guest.time.monotonic", side_effect=times):
                    secure_guest.boot(root, None, None, None, "", shared=shared, loader_regs=(),
                                      relocated_tree=root, split_monitor=True, rng=True, lvds=True,
                                      health=True, desktop=True, brightness=True, early_home=True,
                                      stop=lambda log: ready in log, video=Video(), timeout=4500)
                sent = shared.vm.stdin.write.call_args_list
                self.assertEqual(sum(call.args[0].endswith(START) for call in sent), 1)

        # A late launch has time for a terminal failure marker, not a pass.
        done = ready + b"MID4X10-video-error\n"
        run([0, 4400, 4501], [ready, done])
        run([0, 100, 4400], [ready, done])
        with self.assertRaises(TimeoutError):
            run([0, 4400, 4501, 5300], [ready, ready + b"progress\n"])
        with self.assertRaises(TimeoutError):
            run([0, 4500, 4500], [ready])
        with self.assertRaises(TimeoutError):
            run([0, 4500], [b"booting"])

    def test_host_sd_failure_overrides_guest_success(self):
        for op in (b"read", b"write"):
            error = b"console sd_blk_" + op + b": " + op + b" error on host side"
            for cut in range(1, error.index(b" on host")):
                scanned = secure_guest.check_sd_io(error[:cut])
                with self.assertRaisesRegex(ValueError, "SD host I/O"):
                    secure_guest.check_sd_io(error, scanned)
            with self.assertRaisesRegex(ValueError, "SD host I/O"):
                verify_slot_boot(error + b"\nMID4X10-window-end\n", b"", dw_card=True)

    def test_fatal_console_tail(self):
        from unittest.mock import Mock
        from tee_image import check_system_crash

        start = b"I/boot_progress_system_run(  761): 649298\r\n"
        fatal = b"E/AndroidRuntime(  761): *** FATAL EXCEPTION IN SYSTEM PROCESS: android.display\r\n"
        detail = (b"E/AndroidRuntime(  761): java.lang.RuntimeException: Failed to boot service "
                  b"com.android.server.ConnectivityServiceInitializer: onBootPhase threw an exception during phase 1000\r\n")
        for now, delay in ((1, 3), (4.75, 0.25), (5, 0)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                console = root / "normal.log"
                console.write_bytes(start + fatal)
                (root / "secure.log").touch()
                shared = Mock(dual=False, quad=False)
                shared.vm.poll.return_value = None
                with patch("ram.rockchip_boot.memory_base"), patch("ram.rockchip_boot.verify_handoff"), \
                        patch("ram.secure_guest.time.monotonic", side_effect=[0, now]), \
                        patch("ram.secure_guest.time.sleep",
                              side_effect=lambda _: console.write_bytes(start + fatal + detail)) as sleep:
                    normal, _ = secure_guest.boot(root, None, None, None, "", shared=shared, loader_regs=(),
                                                  relocated_tree=root, split_monitor=True, rng=True, lvds=True,
                                                  health=True, desktop=True, brightness=True, stop=fatal,
                                                  skip_idle=True, timeout=5)
                shared.vm.stdin.write.assert_not_called()
                if delay:
                    sleep.assert_called_once_with(delay)
                    with self.assertRaisesRegex(ValueError, "ConnectivityServiceInitializer boot phase 1000"):
                        check_system_crash(normal)
                else:
                    sleep.assert_not_called()
                    self.assertEqual(normal, start + fatal)
        frame = b"E/AndroidRuntime(  761): \tat android.os.Looper.loop(Looper.java:397)\r\n"
        cause = (b"E/AndroidRuntime(  761): Caused by: com.android.server.bluetooth.jarjar.kotlinx.coroutines."
                 b"TimeoutCancellationException: Timed out waiting for 10000 ms\r\n")
        with self.assertRaisesRegex(ValueError, "Bluetooth coroutine timeout after 10s"):
            check_system_crash(start + fatal + detail + frame * 12 + cause)
        for tail in (frame + cause.replace(b"761", b"762"), frame + cause.replace(b"10000", b"1000"),
                     frame + cause.replace(b" ms", b" ms private"), frame + b"unrelated\n" + cause,
                     frame.replace(b"761", b"762") + cause, frame * 65 + cause, cause):
            with self.assertRaisesRegex(ValueError, "boot phase 1000$"):
                check_system_crash(start + fatal + detail + tail)
        for log in (fatal + detail, start + fatal + detail.replace(b"761", b"762"),
                    start + fatal + detail.replace(b"1000", b"10000"),
                    start + fatal + detail.replace(b"1000", b"1000 private"),
                    start + fatal + b"unrelated\n" + detail):
            with self.assertRaisesRegex(ValueError, "^system_server crashed$"):
                check_system_crash(log)

    def test_idle_console_poll(self):
        from unittest.mock import Mock

        def run(skip, snapshots, clock, grace=False):
            polls = len(snapshots)
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                console = root / "normal.log"
                (root / "secure.log").touch()
                shared = Mock(dual=False, quad=False)
                watch = Mock()
                seen = []

                def poll():
                    if snapshots:
                        console.write_bytes(snapshots.pop(0))
                    return None

                def observe(log):
                    seen.append(log)
                    return log == b"done"

                shared.vm.poll.side_effect = poll
                with patch("ram.rockchip_boot.memory_base"), patch("ram.rockchip_boot.verify_handoff"), \
                        patch("ram.secure_guest.time.sleep"), patch("ram.secure_guest.time.monotonic", side_effect=clock):
                    normal, _ = secure_guest.boot(root, None, None, None, "", shared=shared, loader_regs=(),
                                                  relocated_tree=root, split_monitor=True, rng=True, lvds=True,
                                                  health=True, desktop=True, brightness=True, stop=observe,
                                                  skip_idle=skip, timeout=2700 if grace else 5,
                                                  receiver_grace=grace, loop_watch=watch)
                self.assertEqual(normal, b"done")
                self.assertEqual(watch.observe.call_count, polls)
                return seen

        snapshots = [b"", b"wait", b"wait", b"done"]
        self.assertEqual(run(False, snapshots.copy(), [0, 1, 2, 3]), snapshots)
        self.assertEqual(run(True, snapshots.copy(), [0, 1, 2, 3]), [b"", b"wait", b"done"])
        with self.assertRaisesRegex(TimeoutError, "deadline"):
            run(True, [b"wait", b"wait"], [0, 1, 5])

        dispatch = (b"I/boot_progress_ams_ready(  598): 12345\n"
                    b"I/uc_send_user_broadcast(  598): [0,android.intent.action.BOOT_COMPLETED]\r\n")
        start = b"I/am_proc_start(  598): [0,3080,1000,example,broadcast,{example/.Receiver}]\r\n"
        bound = b"I/am_proc_bound(  598): [0,3080,example]\r\n"
        log = dispatch + start + bound
        run(True, [b"", log, log, b"done"], [0, 1, 2600, 2800], grace=True)
        for bad in (start + bound + dispatch, dispatch + bound + start,
                    dispatch + start + bound.replace(b"598", b"599"),
                    dispatch + start + bound.replace(b"3080", b"3081"),
                    log.replace(b"broadcast,", b"service,"), log.replace(b"[0,", b"[1,")):
            with self.assertRaises(TimeoutError):
                run(True, [b"", bad, bad], [0, 1, 2600, 2700], grace=True)
        with self.assertRaises(TimeoutError):
            run(True, [log, log + start + bound, log], [0, 2200, 2690, 2800], grace=True)
        growing = [log.replace(b"example", b"example%d" % i) for i in range(7)]
        with self.assertRaises(TimeoutError):
            run(True, growing, [0, 2600, 3100, 3600, 4100, 4600, 5100, 5400], grace=True)

    @unittest.skipUnless(os.getenv("DW_VIDEO_BUSY_LOGS"), "needs the VP9 LVDS presentation failure")
    def test_video_canvas_despite_busy_display(self):
        from monitor_slot import check_lvds_present
        from tee_image import verify_boot_completed, verify_desktop, verify_early_home
        from tee_webvideo import END, Video
        folder = Path(os.environ["DW_VIDEO_BUSY_LOGS"])
        log = (folder / "guest.log").read_bytes()
        verify_boot_completed(log, (folder / "tee.log").read_bytes())
        verify_early_home(log)
        verify_desktop(log)
        trace = Video()
        trace.offset = END.search(log).end()
        trace.verify(log)
        check_lvds_present(log[:trace.offset])
        pos = trace.offset
        for event in (b"MidWebVideo: PROVIDER com.android.webview", b"sync_wait(fd=",
                      b"returned: -1 (errno: 62)", b"Failed to commit pset ret=-16 errno=16",
                      b"Composite failed for pipeline LVDS-1", b"present failed for display 0: BAD_DISPLAY",
                      b"MidWebVideo: PASS VP9_WEBM_CANVAS"):
            pos = log.index(event, pos) + len(event)
        with self.assertRaisesRegex(ValueError, "rejected LVDS present"):
            check_lvds_present(log)
        from tee_webvideo import replay
        with self.assertRaisesRegex(ValueError, "rejected LVDS present"):
            replay(log, (folder / "tee.log").read_bytes())

    @unittest.skipUnless(os.getenv("DW_VIDEO_CONTROL_LOGS"), "needs the longer finalizer control")
    def test_video_control(self):
        from tee_webvideo import replay
        folder = Path(os.environ["DW_VIDEO_CONTROL_LOGS"])
        log = (folder / "guest.log").read_bytes()
        secure = (folder / "tee.log").read_bytes()
        self.assertIn(b"\nMID4X10-control-ms=60000\r\n", log)
        replay(log, secure)
        replay(log, secure, audio_continuity=True)
        with self.assertRaisesRegex(ValueError, "virtual USB controller"):
            replay(log, secure, usb=True)
        with self.assertRaisesRegex(ValueError, "audioserver stopped"):
            replay(log + b"\ninit: Service 'audioserver' (pid 111) received SIGABRT\n",
                   secure, audio_continuity=True)
        with self.assertRaisesRegex(ValueError, "audio service timeout"):
            replay(log + b"\nF/TimeCheck(  111): TimeCheck timeout for IAudioPolicyService::listAudioPorts\n",
                   secure, audio_continuity=True)
        for bad in (log + b"\nMID4X10-window-end\n", log.replace(b"FRAME_LAST", b"SKIPPED"),
                    log + b"\npresent failed for display 0: BAD_DISPLAY (2)\n"):
            with self.assertRaises(ValueError):
                replay(bad, secure)

    @unittest.skipUnless(os.getenv("DW_VIDEO_DUAL_LOGS"), "needs the dual-core stock-timeout LVDS run")
    def test_dual_video_after_early_fence_timeout(self):
        from tee_webvideo import replay
        folder = Path(os.environ["DW_VIDEO_DUAL_LOGS"])
        log = (folder / "guest.log").read_bytes()
        secure = (folder / "tee.log").read_bytes()
        check_dual_monitor(log, secure)
        self.assertNotIn(b"MID4X10-control-ms=", log)
        before, after = log.split(b"\nMID4X10-brightness-start\r\n")
        self.assertEqual(before.count(b"sync_wait(fd="), 1)
        self.assertNotIn(b"sync_wait(fd=", after)
        self.assertNotIn(b"Failed to commit pset", log)
        replay(log, secure)

    @unittest.skipUnless(os.getenv("DW_VIDEO_SRGB_SYSTEM") and os.getenv("DW_VIDEO_SRGB_LOGS"),
                         "needs the private sRGB VM image and both consoles")
    def test_dw_video_srgb(self):
        self.check_srgb_guest("DW_VIDEO_SRGB", http=False)

    @unittest.skipUnless(os.getenv("DW_VIDEO_HTTP_SYSTEM") and os.getenv("DW_VIDEO_HTTP_LOGS"),
                         "needs the private loopback HTTP VM image and both consoles")
    def test_dw_video_http(self):
        self.check_srgb_guest("DW_VIDEO_HTTP", http=True)

    @unittest.skipUnless(os.getenv("DW_VIDEO_OPUS_SYSTEM") and os.getenv("DW_VIDEO_OPUS_LOGS"),
                         "needs the private Opus HTTP VM image and both consoles")
    def test_dw_video_opus(self):
        self.check_srgb_guest("DW_VIDEO_OPUS", http=True, opus=True)

    def check_srgb_guest(self, prefix, *, http, opus=False):
        import hashlib
        from io import BytesIO
        import zipfile
        from android.build_webview_probe import video_fixture
        from audit_image import Ext4
        from check_audio_port_timeout import first_frame_report
        from tee_webvideo import replay

        system = Path(os.environ[prefix + "_SYSTEM"])
        folder = Path(os.environ[prefix + "_LOGS"])
        log = (folder / "normal.log").read_bytes()
        secure = (folder / "secure.log").read_bytes()
        apk = Ext4(system).contents("/system/app/MidWebProbe/MidWebProbe.apk", limit=8 << 20)
        with zipfile.ZipFile(BytesIO(apk)) as archive:
            flags = [name for name in archive.namelist() if name.endswith(".marker")]
            expected = ["assets/video.marker", "assets/window.marker", "assets/viewport.marker"]
            if http:
                expected.append("assets/http.marker")
            if opus:
                expected.append("assets/opus.marker")
            self.assertCountEqual(flags, expected)
            self.assertEqual("res/xml/loopback.xml" in archive.namelist(), http)
            for name, data in video_fixture(srgb=True, opus=opus).items():
                actual = archive.read("assets/" + name)
                # Retain replay of the original muted sRGB and HTTP APKs.
                if name == "video.js" and not opus and actual != data:
                    original = ("ad23717f2a8c2ae2a93fbcc372fbd82b577869c2e0b999d8428ae4db1445fec8" if http else
                                "39cc2e4fe5095fa1d27a60399eb4c224ca1a085e4b3d369ed82c0e55bd4ec059")
                    self.assertEqual(hashlib.sha256(actual).hexdigest(), original)
                else:
                    self.assertEqual(actual, data)
        self.assertEqual(log.count(b"MidVideoDiag: DEVICE_VIEWPORT"), 1)
        first_frame_report(log)
        replay(log, secure, window=True, http=http, opus=opus, usb=True, audio_continuity=True, skip_pulse_system=system)
        markers = [b"committed=first", b"committed=last", b"WINDOW_FIRST", b"WINDOW_LAST"]
        if http:
            markers.append(b"HTTP_206_COMPLETE")
        if opus:
            markers.extend([b"OPUS_MEDIA_ACTIVE", b"OPUS_DECODED"])
        for marker in markers:
            self.assertEqual(log.count(marker), 1)
            with self.assertRaisesRegex(ValueError, "VP9 sequence"):
                replay(log.replace(marker, b"missing"), secure, window=True, http=http, opus=opus, usb=True,
                       audio_continuity=True, skip_pulse_system=system)

    def test_opus_audio_shared_memory(self):
        from tee_webvideo import check_audio_memory
        denial = (b"avc:  denied  { write } for  comm=worker scontext=u:r:untrusted_app:s0:c1,c2 "
                  b"tcontext=u:object_r:audioserver_tmpfs:s0 tclass=file permissive=0\r\n")
        for bad in (denial, denial.replace(b"object_r:audioserver_tmpfs:s0 tclass=file",
                                          b"r:audioserver:s0 tclass=memfd_file")):
            with self.assertRaisesRegex(ValueError, "audio shared memory"):
                check_audio_memory(bad)
        for other in (denial.replace(b"write", b"read"), denial.replace(b"audioserver", b"other"),
                      denial.replace(b"untrusted_app", b"other"), denial.replace(b"0\r", b"1\r"),
                      denial.replace(b"for ", b"for\n")):
            check_audio_memory(other)

    def test_dw_video_window(self):
        from io import BytesIO
        from tee_webvideo import Video
        from test_webview_probe import VIDEO, WINDOW
        with self.assertRaisesRegex(ValueError, "require --dw-web-video"):
            early(Path("unused"), dw_web_window=True)
        home = (b"I/UserController( 98): Finished processing BOOT_COMPLETED for u0\r\n"
                b"MID4X10-window-end\r\n")
        for window, good, wrong in ((True, WINDOW, VIDEO), (False, VIDEO, WINDOW)):
            trace = Video(window=window)
            stream = BytesIO()
            with patch("tee_image.verify_desktop"):
                self.assertFalse(trace.observe(home, stream))
            self.assertTrue(trace.observe(home + good, stream))
            trace.verify(home + good)
            with self.assertRaises(ValueError):
                trace.verify(home + wrong)

    def test_dw_video_requires_frame_callback_and_commits(self):
        from tee_webvideo import Video
        from test_webview_probe import WINDOW, frame_window_trace
        home = (b"I/UserController( 98): Finished processing BOOT_COMPLETED for u0\r\n"
                b"MID4X10-window-end\r\n")
        video = Video(frame=True)
        video.offset = len(home)
        good, callback, first, last = frame_window_trace()
        video.verify(home + good)
        for bad in (WINDOW, good.replace(callback, b""), good.replace(first, b""),
                    good.replace(last, b""), good.replace(callback, callback * 2)):
            with self.assertRaisesRegex(ValueError, "VP9 sequence"):
                video.verify(home + bad)

    def test_prompt_before_buffered_video_callback(self):
        from tee_webvideo import Video
        from test_webview_probe import VIDEO_BOOT, WINDOW
        home = (b"I/UserController( 98): Finished processing BOOT_COMPLETED for u0\r\n"
                b"MID4X10-window-end\r\n")
        trace = Video(window=True)
        trace.offset = len(home)
        prompt = b"console:/ $ "
        trace.verify(home + prompt + WINDOW.replace(b"\n", b"\r\n"))
        for bad in (b"extra " + prompt + WINDOW, prompt + b"echo " + WINDOW,
                    prompt + WINDOW.replace(b"1000 98 99", b"1000 97 99"),
                    prompt + WINDOW.replace(b"1000 98 99", b"1001 98 99"),
                    prompt + WINDOW.replace(b"for u0", b"for u1"),
                    prompt + VIDEO_BOOT + WINDOW, WINDOW + prompt + VIDEO_BOOT):
            with self.assertRaisesRegex(ValueError, "different video boot callback"):
                trace.verify(home + bad)
        with self.assertRaisesRegex(ValueError, "failed post-desktop"):
            trace.verify(home + prompt + WINDOW.replace(b"PASS ", b"FAIL "))

    def test_prompt_before_video_process_start(self):
        from tee_webvideo import Video
        from test_webview_probe import LAUNCH, WINDOW
        home = (b"I/UserController( 98): Finished processing BOOT_COMPLETED for u0\r\n"
                b"MID4X10-window-end\r\n")
        trace = Video(window=True)
        trace.offset = len(home)
        prompt = b"console:/ $ "
        launch = LAUNCH.replace(b"top-activity", b"next-top-activity")
        trace.verify(home + WINDOW.replace(LAUNCH, prompt + launch).replace(b"\n", b"\r\n"))
        for bad in (b"extra " + prompt + launch, prompt + b"echo " + launch,
                    prompt + launch.replace(b"   98 ", b"   97 "),
                    prompt + launch.replace(b"10075", b"10076"),
                    prompt + launch.replace(b".Probe}", b".Other}"),
                    prompt + launch + LAUNCH, LAUNCH + prompt + launch):
            with self.assertRaisesRegex(ValueError, "VP9 sequence"):
                trace.verify(home + WINDOW.replace(LAUNCH, bad))

    def test_system_crash_before_video(self):
        from tee_webvideo import Video, replay
        from tee_image import check_system_crash
        start = b"I/boot_progress_system_run( 527): 12345\r\n"
        prefix = b"E/AndroidRuntime(  527): "
        failure = (prefix + b"*** FATAL EXCEPTION IN SYSTEM PROCESS: FinalizerWatchdogDaemon\r\n"
                   + prefix + b"java.util.concurrent.TimeoutException: android.content.res.AssetManager.finalize() "
                   b"timed out after 10 seconds\r\n"
                   + prefix + b"\tat android.content.res.AssetManager.nativeDestroy(Native Method)\r\n")
        for name in (b"AssetManager", b"ApkAssets"):
            log = start + failure.replace(b"AssetManager", name)
            for check in (Video(window=True).verify, lambda data: replay(data, b"", window=True)):
                with self.assertRaisesRegex(ValueError, "system_server crashed during " + name.decode()):
                    check(log)
        for log in (failure, failure + start, start + failure.replace(b"527", b"521", 1),
                    start + failure.replace(b"AssetManager", b"ApkAssets", 1),
                    start + failure.replace(b"10 seconds", b"60 seconds"), start + failure[:-7]):
            with self.assertRaisesRegex(ValueError, "^system_server crashed$"):
                check_system_crash(log)
        with self.assertRaisesRegex(ValueError, "video never requested"):
            Video().verify(start)

    def test_dw_video_controller(self):
        from io import BytesIO
        from tee_webvideo import Video, TRACE, START
        from test_webview_probe import VIDEO, VIDEO_CREATE
        with self.assertRaisesRegex(ValueError, "requires --dw-early-home"):
            early(Path("unused"), dw_web_video=True)
        end = b"MID4X10-window-end\r\n"
        home = b"I/UserController( 98): Finished processing BOOT_COMPLETED for u0\r\n" + end
        trace = Video()
        stream = BytesIO()
        self.assertTrue(trace.observe(b"Kernel panic\n", stream))
        with self.assertRaises(ValueError):
            trace.observe(home, stream)
        self.assertEqual(stream.getvalue(), b"")
        with patch("tee_image.verify_desktop") as verify:
            self.assertFalse(trace.observe(home, stream))
            self.assertFalse(trace.observe(home + VIDEO[:-1], stream))
            self.assertTrue(trace.observe(home + VIDEO, stream))
            verify.assert_called_once_with(home)
        self.assertEqual(stream.getvalue(), TRACE + START)
        self.assertIn(b"wm_create_activity:I", TRACE)
        self.assertIn(b"MidVideoDiag:I", TRACE)
        self.assertIn(b"UserController:I", TRACE)
        self.assertEqual(START.count(b"cmd activity start --user 0"), 1)
        trace.verify(home + VIDEO)
        for bad in (home + VIDEO.replace(VIDEO_CREATE, b""), home.replace(b"98", b"97") + VIDEO,
                    home + VIDEO + b"MID4X10-video-error\n", home + VIDEO.replace(b"PASS ", b"FAIL ")):
            self.assertTrue(trace.observe(bad, stream))
            with self.assertRaises(ValueError):
                trace.verify(bad)

    def test_prompt_before_user_unlock(self):
        from ram.secure_guest import early_home_server
        ready = (b"I/boot_progress_ams_ready(  667): 123\n"
                 b"[  500.010203] init: processing action (sys.boot_completed=1) from (init.rc:1237)\n"
                 b"MID4X10-brightness-end\n"
                 b"I/KeyguardTransitionRepository(  1219): FINISHED transition: TransitionStep("
                 b"from=OFF, to=LOCKSCREEN, value=1.0, transitionState=FINISHED, ownerName=)\n")
        event = b"console:/ $ I/uc_send_user_broadcast(  667): [0,android.intent.action.USER_UNLOCKED]\r\r\n"
        self.assertEqual(early_home_server(ready + event), b"667")
        for bad in (event[:-1], event.replace(b"667", b"6670"), event.replace(b"[0,", b"[1,"),
                    event.replace(b"$ ", b"$ echo "), b"extra " + event, event.replace(b"]", b"] extra")):
            self.assertIsNone(early_home_server(ready + bad))

    def test_discharge_screen_hold(self):
        from monitor_slot import check_screen_hold
        hold = b"MID4X10-screen-hold\r\n"
        release = b"MID4X10-screen-released\r\n"
        wake = b"MID4X10-awake\r\nMID4X10-wake-result=0\r\n"
        check_screen_hold(secure_guest.HOLD_SCREEN + hold + wake + release)
        for bad in (wake + release, hold + wake, hold + hold + wake + release,
                    hold + release + wake, hold + wake.replace(b"=0", b"=1") + release,
                    b"echo " + hold + wake + release):
            with self.assertRaisesRegex(ValueError, "screen hold"):
                check_screen_hold(bad)

    def test_dw_desktop_commands(self):
        from io import BytesIO
        from unittest.mock import Mock

        complete = b"I/UserController(  624): Finished processing BOOT_COMPLETED for u0\r\n"
        sweep = b"MID4X10-brightness-end\r\n"
        unlocked = (b"[  500.010203] init: processing action (sys.boot_completed=1) from (init.rc:1237)\n"
                    b"I/uc_send_user_broadcast(  624): [0,android.intent.action.USER_UNLOCKED]\n"
                    b"I/KeyguardTransitionRepository(  701): FINISHED transition: TransitionStep("
                    b"from=OFF, to=LOCKSCREEN, value=1.0, transitionState=FINISHED, ownerName=test)\n")
        with self.assertRaisesRegex(ValueError, "requires --dw-desktop"):
            early(Path("unused"), dw_early_home=True)
        cases = ((complete, sweep, False, False), (sweep, complete, False, False),
                 (complete, sweep, True, False), (sweep + unlocked, complete, False, True),
                 (unlocked + sweep, complete, True, True))
        from ram.picker_session import PICKER_SESSION
        runs = [(*case, d, False) for case in cases for d in (False, True)]
        runs.append((*cases[-1], False, True))
        for first, last, stock, sample, discharge, picker in runs:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                console = root / "normal.log"
                (root / "secure.log").touch()
                shared = Mock(dual=False, quad=False)
                stream = shared.vm.stdin = BytesIO()
                if sample:
                    first += b"MID4X10-battery-end\r\n"
                records = [b"", b"started service 'surfaceflinger' has pid 315\n",
                           b"I/boot_progress_pms_ready(  624): 259000\n"
                           b"I/boot_progress_ams_ready(  624): 327076\n", first, last,
                           b"MID-picker-end\r\n" if picker else b"done\n"]
                sent = []
                def poll():
                    if records:
                        sent.append(stream.getvalue())
                        with console.open("ab") as out:
                            out.write(records.pop(0))
                    return None

                shared.vm.poll.side_effect = poll
                with patch("ram.rockchip_boot.memory_base"), patch("ram.rockchip_boot.verify_handoff"), \
                        patch("ram.secure_guest.time.sleep"):
                    secure_guest.boot(root, None, None, None, "", shared=shared, loader_regs=(),
                                      relocated_tree=root, split_monitor=True, rng=True, lvds=True,
                                      health=True, desktop=True, brightness=True, stop=None if picker else b"done",
                                      picker=picker, storage_trace=picker, stock_preload=stock, early_home=sample, usb=sample,
                                      wakeup_stats=sample, skip_idle=True, discharging=discharge)
                self.assertEqual(sent[3].count(secure_guest.HOLD_SCREEN), int(discharge))
                self.assertEqual(sent[5].count(secure_guest.RELEASE_SCREEN), int(discharge))
                if discharge:
                    self.assertLess(sent[3].index(secure_guest.HOLD_SCREEN), sent[3].index(b"set-brightness"))
                wake = secure_guest.lvds_wake_command(early=sample, discharging=discharge)
                self.assertEqual(sent[1], b"")
                self.assertIn(b"am_proc_bound:I", sent[2])
                self.assertIn(b"MidRenderDelete:I", sent[2])
                self.assertIn(b"MidRenderRetire:I", sent[2])
                self.assertIn(b"ApkAssetsTime:W", sent[2])
                self.assertEqual(sent[2].count(b"AudioPolicyInterfaceImpl:I"), 1)
                self.assertEqual(sent[2].count(b"MidBt:I"), 1)
                self.assertEqual(sent[2].count(b"MidRotation:I"), 1)
                self.assertEqual(sent[2].count(secure_guest.TRANSITION_LOG), int(picker))
                self.assertIn(b"AssetManagerTime:W", sent[2])
                preload = b"cmd activity set-app-zygote-preload-timeout 90000"
                self.assertNotIn(preload, sent[2])
                self.assertEqual(stream.getvalue().count(preload), 0 if stock else 1)
                if not stock:
                    self.assertLess(sent[3].index(preload), sent[3].index(b"dumpsys -t 45 battery"))
                timers = b"dumpsys -t 90 batterystats -c"
                self.assertEqual(sent[3].count(timers), int(sample))
                if sample:
                    self.assertIn(b"(battery|ac|usb|gpio-keys)", sent[3])
                    self.assertLess(sent[3].index(timers), sent[3].index(b"dumpsys -t 45 battery"))
                self.assertNotIn(b"set-brightness", sent[2])
                self.assertLess(sent[3].index(b"dumpsys -t 45 battery"), sent[3].index(b"set-brightness"))
                self.assertNotIn(secure_guest.DW_DESKTOP, sent[4])
                self.assertEqual(sent[5].count(b"dumpsys -t 90 window -a"), 2 if sample else 1)
                if sample:
                    self.assertNotIn(b"dumpsys -t 45 usb", sent[3])
                    self.assertEqual(sent[4].count(b"dumpsys -t 45 usb"), 1)
                    self.assertLess(sent[4].index(b"dumpsys -t 45 usb"), sent[4].index(wake))
                    self.assertEqual(sent[4].count(wake), 1)
                    self.assertEqual(sent[5], sent[4]
                                     + (secure_guest.TRANSITION_REPLAY if picker else b"")
                                     + secure_guest.DW_WINDOW_SAMPLE
                                     + (PICKER_SESSION if picker else b""))
                    self.assertEqual(sent[5].count(b"cmd window dismiss-keyguard"), 1)
                else:
                    self.assertEqual(sent[5].count(wake), 1)
                self.assertEqual(stream.getvalue(), sent[5])
                self.assertNotIn(b"bluetooth_manager", sent[5])

    def test_dw_desktop_stop_after_matched_process_death(self):
        surface = b"init: ... started service 'surfaceflinger' has pid 315\n"
        start = b"I/am_proc_start(  611): [0,1609,10066,com.android.launcher3,bound-service,{}]\r\n"
        died = b"I/am_proc_died(  611): [0,1609,com.android.launcher3,0,5]\r\n"

        def stop(events):
            return slot_observed(surface + events, h5_client=False, framework=False, health=True,
                                 desktop=True, lvds=True, brightness=True)

        self.assertTrue(stop(start + died))
        self.assertTrue(stop((start + died).replace(b"launcher3", b"systemui")))
        self.assertFalse(stop((start + died).replace(b"launcher3", b"settings")))
        self.assertFalse(stop(died + start))
        self.assertFalse(stop(start + died[:-1]))
        for old, new in ((b"611", b"610"), (b"1609", b"16090"), (b"[0,", b"[1,"),
                         (b"launcher3", b"systemui"), (b"launcher3", b"launcher3:other")):
            self.assertFalse(stop(start + died.replace(old, new)))

    def test_desktop_exit_kill_evidence(self):
        from monitor_slot import desktop_exit_report
        for tag in (b"am_kill:I", b"lowmemorykiller:I"):
            self.assertIn(tag, secure_guest.LVDS_DESKTOP_LOG.split())
        services = (b"init: ... started service 'zygote' has pid 346\r\n"
                    b"init: ... started service 'lmkd' has pid 236\r\n")
        start = b"I/am_proc_start( 611): [0,1609,10066,com.android.launcher3,bound-service,{}]\n"
        died = b"I/am_proc_died( 611): [0,1609,com.android.launcher3,0,5]\n"
        signal = b"I/Zygote  ( 346): Process 1609 exited due to signal 9 (Killed)\r\n"
        am = b"I/am_kill ( 611): [0,1609,com.android.launcher3,0,private reason,256]\n"
        lmk = (b"I/lowmemorykiller( 236): Kill 'com.android.launcher3' (1609), uid 10066, "
               b"oom_score_adj 0 to free 4321kB rss, 200kB anon rss, 0kb swap\n")
        basic = "desktop process exited during LVDS observation: com.android.launcher3"

        def report(events):
            return desktop_exit_report(services + start + events + died)

        self.assertEqual(report(signal), basic + " (SIGKILL)")
        self.assertEqual(report(am + signal), basic + " (SIGKILL) with ActivityManager kill event")
        self.assertEqual(report(lmk + signal), basic + " (SIGKILL) with lmkd kill event")
        for record, field in ((signal, b"346"), (am, b"611"), (lmk, b"236"), (lmk, b"10066"),
                              (am, b"launcher3"), (lmk, b"launcher3"), (signal, b"1609")):
            self.assertEqual(report(record.replace(field, b"other")), basic)
            self.assertEqual(desktop_exit_report(services + record + start + died + record), basic)

    def test_desktop_exit_anr_attribution(self):
        from monitor_slot import desktop_exit_report
        start = b"I/am_proc_start(  611): [0,1609,10066,com.android.systemui,bound-service,{}]\r\n"
        died = b"I/am_proc_died(  611): [0,1609,com.android.systemui,-800,0]\r\n"
        tag = b"E/ActivityManager(  611): "
        anr = (tag + b"ANR in com.android.systemui\r\n" + tag + b"PID: 1609\r\n"
               + tag + b"Reason: ContentProvider not responding\r\n")
        basic = "desktop process exited during LVDS observation: com.android.systemui"
        self.assertIsNone(desktop_exit_report(start + anr))
        self.assertEqual(desktop_exit_report(start + anr + died), basic + " after ContentProvider ANR")
        keyguard = anr.replace(b"ContentProvider not responding",
                               b"executing service com.android.systemui/.keyguard.KeyguardService, waited 1048357ms")
        self.assertEqual(desktop_exit_report(start + keyguard + died), basic + " after KeyguardService ANR")
        self.assertIsNone(desktop_exit_report(start + keyguard))
        for old, new in ((b"611", b"612"), (b"1609", b"16090"), (b"systemui/", b"launcher3/"),
                         (b"1048357ms", b"1048357ms private"), (b"1048357ms", b"0ms")):
            self.assertEqual(desktop_exit_report(start + keyguard.replace(old, new) + died), basic)
        self.assertEqual(desktop_exit_report(anr + start + died), basic)
        self.assertEqual(desktop_exit_report(start + died + anr), basic)
        for old, new in ((b"611", b"612"), (b"1609", b"16090"), (b"systemui", b"launcher3"),
                         (b"not responding", b"not responding in private data")):
            self.assertEqual(desktop_exit_report(start + anr.replace(old, new) + died), basic)

    def test_shade_focus_timeout(self):
        from monitor_slot import desktop_exit_report
        start = b"I/am_proc_start(  611): [0,1609,10066,com.android.systemui,bound-service,{}]\n"
        died = b"I/am_proc_died(  611): [0,1609,com.android.systemui,-800,0]\n"
        stack = b"I/ActivityManager(  611): Collecting stacks for pid 1609 into temporary file temp_anr_42.txt\n"
        awake = b"MID4X10-awake\n"
        window = (b"  Window #2 Window{a7f u0 NotificationShade}:\n"
                  b"    mDisplayId=0 mSession=Session{fb 1609:u0a10066} mClient=private\n"
                  b"    mOwnerUid=10066 showForAllUsers=true package=com.android.systemui appop=NONE\n")
        tag = b"E/ActivityManager(  611): "
        anr = (tag + b"ANR in com.android.systemui\n" + tag + b"PID: 1609\n"
               + tag + b"Reason: Input dispatching timed out (a7f NotificationShade is not responding. "
               b"Waited 250007ms for FocusEvent(hasFocus=true)).\n")
        basic = "desktop process exited during LVDS observation: com.android.systemui"
        focus = basic + " after NotificationShade focus ANR"
        self.assertEqual(desktop_exit_report(start + stack + awake + window + anr + died),
                         focus + " (stack collection before wake confirmation)")
        for markers in (b"", awake + stack, stack * 2 + awake, stack + awake * 2,
                        stack.replace(b"1609", b"16") + awake, stack.replace(b"611", b"612") + awake):
            self.assertEqual(desktop_exit_report(start + markers + window + anr + died), focus)
        for old, new in ((b"a7f", b"ba7f"), (b"u0 ", b"u1 "), (b"1609:", b"160:"),
                         (b"=10066", b"=10067"), (b"=0 ", b"=1 "), (b"systemui ", b"systemui.x ")):
            self.assertEqual(desktop_exit_report(start + window.replace(old, new) + anr + died), basic)
        for old, new in ((b"true", b"false"), (b"250007ms", b"0ms"), (b"611", b"612"),
                         (b"1609", b"16090"), (b")).", b")). private")):
            self.assertEqual(desktop_exit_report(start + window + anr.replace(old, new) + died), basic)
        self.assertEqual(desktop_exit_report(start + anr + window + died), basic)
        self.assertIsNone(desktop_exit_report(start + window + anr))

    @unittest.skipUnless(os.getenv("DW_SHADE_LOG") and os.getenv("DW_UI_PROVIDER_LOG"), "private SystemUI traces")
    def test_private_shade_and_provider(self):
        from monitor_slot import desktop_exit_report
        for key, reason in (("DW_SHADE_LOG", "NotificationShade focus"), ("DW_UI_PROVIDER_LOG", "ContentProvider")):
            log = Path(os.environ[key]).read_bytes()
            self.assertEqual(desktop_exit_report(log), "desktop process exited during LVDS observation: "
                             f"com.android.systemui after {reason} ANR (stack collection before wake confirmation)")

    def test_desktop_exit_finalizer_attribution(self):
        from monitor_slot import desktop_exit_report
        start = b"I/am_proc_start(  611): [0,1609,10066,com.android.launcher3,bound-service,{}]\n"
        died = b"I/am_proc_died(  611): [0,1609,com.android.launcher3,0,2]\n"
        tag = b"E/AndroidRuntime( 1609): "
        failure = (tag + b"FATAL EXCEPTION: FinalizerWatchdogDaemon\r\n"
                   + tag + b"Process: com.android.launcher3, PID: 1609\r\n"
                   + tag + b"java.util.concurrent.TimeoutException: android.content.res.ApkAssets.finalize()"
                   b" timed out after 10 seconds\r\n"
                   + tag + b"\tat android.content.res.ApkAssets.nativeDestroy(Native Method)\r\n")
        basic = "desktop process exited during LVDS observation: com.android.launcher3"
        for resource in (b"ApkAssets", b"AssetManager"):
            log = start + failure.replace(b"ApkAssets", resource) + died
            self.assertEqual(desktop_exit_report(log), basic + " after " + resource.decode() + " finalizer timeout")
        for old, new in ((b"1609", b"1610"), (b"launcher3", b"systemui"), (b"10 seconds", b"1 second"),
                         (b"ApkAssets", b"AssetManager"), (b"nativeDestroy", b"other")):
            self.assertEqual(desktop_exit_report(start + failure.replace(old, new, 1) + died), basic)
        self.assertEqual(desktop_exit_report(start + died + failure), basic)
        path_failure = failure.replace(b"android.content.res.ApkAssets.nativeDestroy",
                                       b"android.util.PathParser.nFinalize").replace(
            b"android.content.res.ApkAssets", b"android.util.PathParser$PathData")
        sample = (start + path_failure + died).replace(b"launcher3", b"systemui")
        systemui = basic.replace("launcher3", "systemui")
        self.assertEqual(desktop_exit_report(sample), systemui + " after PathParser$PathData finalizer timeout")
        for field in (b"PathParser$PathData", b"nFinalize"):
            self.assertEqual(desktop_exit_report(sample.replace(field, b"other")), systemui)

    def test_dw_desktop_brightness_stop_policy(self):
        surface = b"init: ... started service 'surfaceflinger' has pid 315\n"
        sweep = b"MID4X10-brightness-end\r\n"
        timeout = b"MID4X10-display-timeout\r\n"
        watchdog = b"W/Watchdog( 1026): *** WATCHDOG KILLING SYSTEM PROCESS: Blocked in handler\n"
        goodbye = b"W/Watchdog( 1026): *** GOODBYE!\r\n"
        for log, done in ((surface + sweep, False), (surface + timeout, True),
                          (surface + b"MID4X10-panel-end\n", False),
                          (surface + b"MID4X10-battery-error\n", True),
                          (surface + sweep + b"echo MID4X10-window-end\n", False),
                          (surface + sweep + b"MID4X10-window-end\n", True),
                          (surface + sweep + b"MID4X10-window-error\n", True),
                          (surface + watchdog, False), (surface + watchdog + timeout, False),
                          (surface + watchdog + goodbye, True)):
            with self.subTest(log=log):
                self.assertEqual(slot_observed(log, h5_client=False, framework=False, health=True,
                                               desktop=True, lvds=True, brightness=True), done)

    @unittest.skipUnless(all(os.getenv(key) for key in
                             ("DW_DRAW_PENDING_LOGS", "DW_PHASE_LOGS", "DW_WEB_PAGE_LOGS")),
                         "needs early Launcher, StatusBar and fully drawn guest samples")
    def test_early_draw_recordings(self):
        import re
        from tee_image import verify_early_home
        with tempfile.TemporaryDirectory() as tmp:
            for index, key in enumerate(("DW_DRAW_PENDING_LOGS", "DW_WEB_PAGE_LOGS", "DW_PHASE_LOGS"), 1):
                log = (Path(os.environ[key]) / "guest.log").read_bytes()
                dump, = re.findall(rb"^MID4X10-early-window-start\r*\n(.*?)^MID4X10-early-window-end\r*$",
                                   log, re.M | re.S)
                (Path(tmp) / str(index)).write_bytes(dump.replace(b"\r\n", b"\n"))
                if index == 1:
                    end = b"\nMID4X10-early-window-end\r\n"
                    before, after = log.split(end)
                    with self.assertRaisesRegex(ValueError, "unverified surface for com.android.launcher3"):
                        verify_early_home(before + end)
                    self.assertTrue(b"ReferenceQueueDaemon timed out while targeting "
                                    b"android.graphics.HardwareRenderer$DestroyContextRunnable" in after)
                    self.assertTrue(b"am_proc_died(  655): [0,1832,com.android.launcher3," in after)
                    self.assertTrue(b"am_proc_start(  655): [0,3225,10066,com.android.launcher3," in after)
                    with self.assertRaisesRegex(ValueError, "missing or repeated start of com.android.launcher3"):
                        verify_early_home(log)
            # Pass guest data as files, never as shell source.
            fixture = b'sleep() { :; }\ndumpsys() { cat "$draw_try"; }\n'
            result = subprocess.check_output(["sh"], cwd=tmp, timeout=5,
                                             input=fixture + secure_guest.DRAW_WAIT + b"echo sample\n")
            self.assertEqual(result, b"MID4X10-draw-wait=1\nMID4X10-draw-wait=2\nsample\n")

    @unittest.skipUnless(os.getenv("DW_LOCK_READY_LOGS"), "needs the 90-second lock query control")
    def test_early_lock_ready(self):
        import re
        from tee_image import verify_early_home, verify_first_user
        folder = Path(os.environ["DW_LOCK_READY_LOGS"])
        end = b"\nMID4X10-early-window-end\r\n"
        before, marker, _ = (folder / "guest.log").read_bytes().partition(end)
        self.assertEqual(marker, end)
        # Later process failures are checked separately by the full desktop gate.
        log = before + end
        server, _ = verify_first_user(log, (folder / "tee.log").read_bytes())
        verify_early_home(log)
        ui, = re.findall(rb"^I/am_proc_start\( *" + server + rb"\): \[0,(\d+),\d+,com\.android\.systemui,",
                         log, re.M)
        events = re.findall(rb"^MID4X10-(awake|lock-check=[^\r\n]*|requested|wake-result=[^\r\n]*)(?=\r?$)",
                            log, re.M)
        self.assertEqual(events, [b"awake", b"lock-check=ready", b"requested", b"wake-result=0"])
        transition = (rb"^I/KeyguardTransitionRepository *\( *" + ui
                      + rb"\): FINISHED transition: TransitionStep\(from=(\w+), to=(\w+), "
                      rb"value=1\.0, transitionState=FINISHED,")
        before, after = log.split(b"\nMID4X10-requested\r\n")
        self.assertIn((b"OFF", b"LOCKSCREEN"), re.findall(transition, before, re.M))
        self.assertNotIn((b"LOCKSCREEN", b"GONE"), re.findall(transition, before, re.M))
        self.assertEqual(re.findall(transition, after, re.M), [(b"LOCKSCREEN", b"GONE")])

    @unittest.skipUnless(os.getenv("DW_LOCK_TIMEOUT_LOGS"), "needs a private DW wake failure")
    def test_early_lock_timeout(self):
        from tee_image import verify_early_home
        log = (Path(os.environ["DW_LOCK_TIMEOUT_LOGS"]) / "guest.log").read_bytes()
        before, dump = log.split(b"\nMID4X10-early-window-start\r\n")
        dump = dump.split(b"\nMID4X10-early-window-end\r\n")[0]
        import re
        events = re.findall(rb"^MID4X10-(?:awake|lock-check=[a-z]+|requested|wake-result=[0-9]+)(?=\r?$)",
                            before, re.M)
        self.assertEqual(events, [b"MID4X10-awake", b"MID4X10-lock-check=timeout", b"MID4X10-wake-result=1"])
        self.assertTrue(b" u0 NotificationShade}" in dump and b" u0 com.android.launcher3/" in dump)
        with self.assertRaisesRegex(ValueError, "early focus check failed"):
            verify_early_home(log)

    @unittest.skipUnless(os.getenv("DW_DRAW_FATAL_LOGS"), "needs the private post-draw crash")
    def test_fatal_after_draw(self):
        from tee_image import verify_early_home
        log = (Path(os.environ["DW_DRAW_FATAL_LOGS"]) / "guest.log").read_bytes()
        fatal = b"E/AndroidRuntime( 1907): FATAL EXCEPTION: FinalizerWatchdogDaemon"
        before, after = log.split(fatal, 1)
        self.assertTrue(b"\nMID4X10-draw-wait=1\r\n" in before)
        self.assertTrue(b"android.content.res.ApkAssets.finalize() timed out after 10 seconds" in after)
        verify_early_home(before)
        with self.assertRaisesRegex(ValueError, "fatal desktop exception"):
            verify_early_home(before + fatal + b"\r\n")

    def test_early_draw_wait(self):
        launcher = b"com.android.launcher3/com.android.launcher3.uioverrides.QuickstepLauncher"
        drawn = b"      Surface: shown=true      mDrawState=HAS_DRAWN       mLastHidden=false"
        pending = b"      Surface: shown=false      mDrawState=DRAW_PENDING       mLastHidden=true"

        def run(home, bar, title=launcher):
            fixture = (b'sleep() { :; }\ndumpsys() {\n'
                       b'[ "$*" = "-t 45 window windows" ] || return 1\n'
                       b'echo "  Window #4 Window{cd7 u0 StatusBar}:"\necho "' + bar +
                       b'"\necho "  Window #7 Window{abc u0 ' + title + b'}:"\n'
                       b'if [ "$draw_try" = 1 ]; then echo "' + pending +
                       b'"; else echo "' + home + b'"; fi\n'
                       b'echo "  Window #8 Window{fff u0 Other}:"\necho "' + drawn + b'"\n}\n')
            return subprocess.check_output(["sh"], input=fixture + secure_guest.DRAW_WAIT +
                                           b"echo sample\n", timeout=5)

        self.assertEqual(run(drawn, drawn), b"MID4X10-draw-wait=1\nsample\n")
        for result in (run(drawn, pending), run(pending, drawn), run(drawn, drawn, launcher + b"2")):
            self.assertEqual(result.count(b"MID4X10-draw-wait="), 3)
            self.assertTrue(result.endswith(b"sample\n"))
        self.assertLess(secure_guest.EARLY_HOME.index(secure_guest.DRAW_WAIT),
                        secure_guest.EARLY_HOME.index(b"echo MID4X10-early-window-start"))

    def test_brightness_console(self):
        from check_pwm import check_sweep

        # Substitute all Android commands. No connected device or VM required.
        fixture = b"""
logcat() { :; }
sleep() { :; }
seq() { echo 1 2; }
getprop() { [ "$1" = sys.boot_completed ] && echo 1; }
settings() { [ "$*" = "put system screen_off_timeout 600000" ]; }
input() { [ "$*" = "keyevent WAKEUP" ]; }
dumpsys() {
    case "$3" in
        power) echo "Power Manager State:"
               if [ "$i" = 2 ]; then echo "  mBootCompleted=true"; fi
               echo "  mSystemReady=true" ;;
        display) echo "  mScreenState=ON"; echo "  mScreenBrightness=$v"
                 echo "  mScreenUpdatePending=false"; echo "  mActualBacklight=$v"
                 echo "  mBacklightChangeInProgress=false" ;;
    esac
}
cmd() {
    case "$2" in
        set-brightness)
            case "$3" in
                0.25) duty=458 ;;
                0.75) duty=1390 ;;
                0.5) duty=924 ;;
                *) return 1 ;;
            esac
            echo "MID4X10-PWM0 period=1856 duty=$duty ctrl=11" ;;
        get-brightness) echo "$v" ;;
        *) return 1 ;;
    esac
}
"""
        def run(script):
            return subprocess.check_output(["sh"], input=script + secure_guest.BRIGHTNESS, timeout=5)

        self.assertIn(b"'*:F'", secure_guest.BRIGHTNESS)
        check_sweep(run(fixture), require_boot=True)
        readback = b'get-brightness) echo "$v"'
        for previous in (b"0.75", b"0.7519685"):
            delayed = fixture.replace(readback, b'get-brightness) if [ "$v:$retried" = 0.5:0 ]; '
                                      b'then echo ' + previous + b'; else echo "$v"; fi')
            result = run(delayed)
            self.assertEqual(result.count(b"MID4X10-reapply=0.5"), 1)
            check_sweep(result, require_boot=True)
            stuck = run(delayed.replace(b'"$v:$retried" = 0.5:0', b'"$v" = 0.5'))
            self.assertEqual(stuck.count(b"MID4X10-reapply=0.5"), 1)
            self.assertIn(b"MID4X10-brightness-timeout", stuck)
            with self.assertRaises(ValueError):
                check_sweep(stuck, require_boot=True)
        invalid = run(fixture.replace(readback, b'get-brightness) echo 0.1'))
        self.assertNotIn(b"MID4X10-reapply", invalid)
        self.assertIn(b"MID4X10-brightness-timeout", invalid)
        self.assertIn(b"MID4X10-brightness-wait=setting\n", invalid)
        self.assertNotIn(b"MID4X10-brightness-wait=", run(fixture))
        self.assertLess(max(map(len, secure_guest.BRIGHTNESS_SWEEP.splitlines())), 4096)
        late = fixture.replace(b'echo "  mScreenBrightness=$v"',
                               b'if [ "$wait_s" = 8 ]; then echo "  mScreenBrightness=0.1"; '
                               b'else echo "  mScreenBrightness=$v"; fi')
        check_sweep(run(late), require_boot=True)
        for field, stale in ((b"mScreenUpdatePending=false", b"mScreenUpdatePending=true"),
                             (b"mActualBacklight=$v", b"mActualBacklight=0.1"),
                             (b"mBacklightChangeInProgress=false", b"mBacklightChangeInProgress=true")):
            result = run(fixture.replace(field, stale))
            reason = {b"mScreenUpdatePending=false": b"pending", b"mActualBacklight=$v": b"backlight",
                      b"mBacklightChangeInProgress=false": b"changing"}[field]
            self.assertIn(b"MID4X10-brightness-wait=" + reason + b"\n", result)
            self.assertIn(b"MID4X10-brightness-timeout", result)
            self.assertNotIn(b"MID4X10-request=0.75", result)
        pending = fixture.replace(b'echo "  mBacklightChangeInProgress=false"',
                                  b'if [ "$wait_s" = 8 ]; then echo "  mBacklightChangeInProgress=true"; '
                                  b'else echo "  mBacklightChangeInProgress=false"; fi')
        check_sweep(run(pending), require_boot=True)
        changing = b'echo "  mBacklightChangeInProgress=true"'
        stable = b'echo "  mBacklightChangeInProgress=false"'
        settling = b"MID4X10-brightness-settling="
        fifth = fixture.replace(stable, b'if [ "$wait_s" = 6 ]; then ' + stable + b'; else ' + changing + b'; fi')
        result = run(fifth)
        self.assertEqual(result.count(settling), 3)
        check_sweep(result, require_boot=True)
        stuck = fixture.replace(stable, changing)
        self.assertEqual(run(stuck).count(settling), 2)
        for invalid in (stuck.replace(b"mActualBacklight=$v", b"mActualBacklight=0.1"),
                        stuck.replace(b"mScreenUpdatePending=false", b"mScreenUpdatePending=true"),
                        stuck.replace(changing, changing + b'; if [ -n "$v" ]; then return 1; fi')):
            result = run(invalid)
            self.assertNotIn(settling, result)
            self.assertIn(b"MID4X10-brightness-timeout", result)
        reverted = run(fifth.replace(readback, b'get-brightness) if [ "$v:$wait_s" = 0.75:6 ]; '
                                     b'then echo 0.25; else echo "$v"; fi'))
        self.assertNotIn(b"MID4X10-reapply", reverted)
        self.assertIn(b"MID4X10-brightness-timeout", reverted)
        duty = b"MID4X10-PWM0 period=1856 duty=924 ctrl=11"
        late_pwm = run(fifth).replace(duty, b"") + duty + b"\n"
        with self.assertRaises(ValueError):
            check_sweep(late_pwm, require_boot=True)
        field = b'echo "  mScreenBrightness=$v"'
        for fault in (b'echo "  mScreenBrightness=0.1"',
                      field + b'; if [ -n "$v" ]; then return 1; fi',
                      field + b'; if [ -n "$v" ]; then echo "DUMP TIMEOUT"; fi'):
            broken = fixture.replace(field, fault)
            result = run(broken)
            self.assertIn(b"MID4X10-brightness-timeout", result)
            self.assertNotIn(b"MID4X10-request=0.75", result)
            with self.assertRaises(ValueError):
                check_sweep(result, require_boot=True)
        # The battery saver can lag the power service and report a different value.
        end = b'echo "  mSystemReady=true"'
        two = fixture.replace(end, end + b'; echo "Battery saver:"; echo "  mBootCompleted=false"')
        check_sweep(run(two), require_boot=True)
        for malformed in (two.replace(b'mBootCompleted=true', b'mBootCompleted=false').replace(
                b'Battery saver:"; echo "  mBootCompleted=false', b'Battery saver:"; echo "  mBootCompleted=true'),
                two.replace(end, b':'), two.replace(b'Power Manager State:', b'Other:'),
                two.replace(b'mBootCompleted=true"', b'mBootCompleted=true"; echo "  mBootCompleted=true"'),
                two.replace(end, end + b'; echo "DUMP TIMEOUT"'),
                two.replace(end, end + b'; echo "Permission Denial"')):
            result = run(malformed)
            self.assertIn(b"MID4X10-display-timeout", result)
            self.assertNotIn(b"MID4X10-request", result)
        # These partial dumps contain the desired fields but never complete.
        long_poll = fixture.replace(b"echo 1 2;", b"command seq 1 40;").replace(
            b"sleep() { :;", b"sleep() { echo retry-delay;").replace(
            b'[ "$i" = 2 ]', b'[ "$i" -ge 1 ]')
        waiting = long_poll.replace(b'[ "$i" -ge 1 ]', b'[ "$i" -ge 14 ]').replace(
            b'mBootCompleted=true"; fi', b'mBootCompleted=true"; else echo "  mBootCompleted=false"; fi')
        result = run(waiting)
        self.assertEqual(result.splitlines().count(b"MID4X10-panel-wait=power-pending"), 13)
        check_sweep(result, require_boot=True)
        for suffix, reason, limit in ((b'', b'power-pending', 30), (b'; return 1', b'power-dump', 12),
                                      (b'; echo "DUMP TIMEOUT"', b'power-timeout', 12)):
            blocked = long_poll.replace(b'mBootCompleted=true"', b'mBootCompleted=false"' + suffix)
            result = run(blocked)
            self.assertEqual(result.splitlines().count(b"MID4X10-panel-wait=" + reason), limit)
            self.assertIn(b"MID4X10-display-timeout", result)
            self.assertNotIn(b"MID4X10-request", result)
        for field in (b'mBootCompleted=true"', b'mScreenState=ON"'):
            stalled = long_poll.replace(field, field + b'; echo "DUMP TIMEOUT"; return 1')
            result = run(stalled)
            self.assertIn(b"MID4X10-display-timeout", result)
            self.assertNotIn(b"MID4X10-request", result)
            self.assertEqual(result.count(b"retry-delay"), 11)
            reason = b"power-timeout" if b"BootCompleted" in field else b"display-timeout"
            self.assertEqual(result.splitlines().count(b"MID4X10-panel-wait=" + reason), 12)
        for tag, broken in ((b"settings", fixture.replace(b"settings() {", b"settings() { return 1;")),
                            (b"input", fixture.replace(b"input() {", b"input() { return 1;")),
                            (b"screen-off", fixture.replace(b"mScreenState=ON", b"mScreenState=OFF")),
                            (b"power-dump", fixture.replace(b"mBootCompleted=true", b"unrelated")),
                            (b"display-dump", fixture.replace(b"mScreenState=ON", b"unrelated"))):
            result = run(broken)
            self.assertIn(b"MID4X10-panel-wait=" + tag, result.splitlines())
            self.assertNotIn(b"MID4X10-request", result)
        for early in (fixture.replace(b"echo 1;", b"echo 0;"),
                      fixture.replace(b"mBootCompleted=true", b"mBootCompleted=false")):
            result = run(early)
            self.assertIn(b"MID4X10-display-timeout", result)
            self.assertNotIn(b"MID4X10-request", result)
        with self.assertRaisesRegex(ValueError, "framework stopped"):
            check_sweep(run(fixture) + b"*** WATCHDOG KILLING SYSTEM PROCESS: blocked")
        timeout = run(fixture.replace(b"mScreenState=ON", b"mScreenState=OFF"))
        self.assertIn(b"MID4X10-display-timeout", timeout)
        self.assertNotIn(b"MID4X10-request", timeout)
        with self.assertRaises(ValueError):
            check_sweep(timeout)

    def test_framework_stop(self):
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor-graphics"):
            early(Path("unused"), qemu_monitor_framework=True)
        surface = b"init: ... started service 'surfaceflinger' has pid 315\n"
        exit_line = b"init: Service 'vendor.mid4x10-vm-hci' (pid 374) exited with status 0\n"
        run = b"I/boot_progress_system_run(  521): 200123\r\n"
        frame = b"MID4X10 VKMS 1024x600 planes=1 varied=1 crc=11111111\r\n"
        self.assertTrue(slot_observed(surface, h5_client=False, framework=False))
        self.assertFalse(slot_observed(surface, h5_client=True, framework=False))
        self.assertTrue(slot_observed(surface + exit_line, h5_client=True, framework=False))
        complete = surface + exit_line + run + frame + frame.replace(b"11111111", b"22222222")
        self.assertTrue(slot_observed(complete, h5_client=True, framework=True))
        for bad in (complete.replace(exit_line, b""), complete.replace(run, b""),
                    complete.replace(b"22222222", b"11111111"), frame + frame + surface + exit_line + run):
            self.assertFalse(slot_observed(bad, h5_client=True, framework=True))
        self.assertTrue(slot_observed(surface + b"Kernel panic", h5_client=True, framework=True))

    def test_monitor_cpu_mismatch(self):
        from ram.rockchip_boot import command
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            plat = work / "src/core/arch/arm/plat-mid4x10"
            plat.mkdir(parents=True)
            (plat / "platform_config.h").write_text("#define GICD_BASE 0x08000000\n#define GICC_BASE 0x08010000\n")
            (work / "out").mkdir()
            config = work / "out/conf.mk"
            base = ("CFG_TZDRAM_START=0x68400000\nCFG_TZDRAM_SIZE=0xe00000\n"
                    "CFG_SHMEM_START=0x69200000\nCFG_SHMEM_SIZE=0x200000\nCFG_PL011=y\n")
            for n, psci, dual, quad in ((1, "n", True, False), (2, "y", False, False),
                                        (2, "n", True, False), (4, "y", True, False),
                                        (2, "y", False, True), (4, "n", False, True),
                                        (4, "y", False, False)):
                config.write_text(base + f"CFG_TEE_CORE_NB_CORE={n}\nCFG_PSCI_ARM32={psci}\n"
                                  "CFG_BOOT_SECONDARY_REQUEST=y\n")
                with self.assertRaisesRegex(ValueError, "four-core" if quad else "two-core"):
                    command(work, work, None, None, "", card=work / "sd.raw", product_boot=True,
                            relocated_tree=b"tree", dual=dual, quad=quad)

    def test_shared_cpu_profile_mismatch(self):
        from unittest.mock import Mock
        for guest, requested in ((False, True), (True, False)):
            shared = Mock(dual=False, quad=guest)
            with self.assertRaisesRegex(ValueError, "shared monitor"):
                secure_guest.boot(Path("."), None, None, None, "", quad=requested,
                                  shared=shared, split_monitor=True, rng=True,
                                  loader_regs=(0,), relocated_tree=b"tree")
            shared.resume.assert_not_called()

    def test_quad_requires_secure_slot(self):
        for args in ({}, {"qemu_monitor": ("monitor",), "qemu_dual": True}):
            with self.assertRaisesRegex(ValueError, "quad requires"):
                early(Path("unused"), qemu_quad=True, **args)
        with self.assertRaisesRegex(ValueError, "four CPUs"):
            secure_guest.boot(Path("."), None, None, None, "", quad=True)
        for args in ({}, {"single": True, "secure": True}):
            with self.assertRaisesRegex(ValueError, "quad requires"):
                virt_psci_tree(Path("unused"), quad=True, **args)

    @unittest.skipUnless(os.getenv("QUAD_SD_LOGS"), "needs the four-core monitor SD logs")
    def test_quad_guest(self):
        logs = Path(os.environ["QUAD_SD_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        secure = (logs / "secure.log").read_bytes()
        check_dual_monitor(normal, secure, quad=True)
        verify_handoff(normal, split=True, ram_base=0x60000000, logo=True)
        with self.assertRaises(ValueError):
            check_dual_monitor(normal, secure)

    def test_dual_monitor(self):
        normal = (b"psci: SMC Calling Convention v1.0\nsmp: Bringing up secondary CPUs ...\n"
                  b"smp: Brought up 1 node, 2 CPUs\noptee: initialized driver\n")
        secure = (b"Primary CPU switching to normal world boot\nSecondary CPU 1 initializing\n"
                  b"Secondary CPU 1 switching to normal world boot\n")
        check_dual_monitor(normal, secure)
        for log in (normal * 2, normal.replace(b"2 CPUs", b"1 CPU"), normal.replace(b"SMC", b"HVC"),
                    b"\n".join(normal.splitlines()[::-1])):
            with self.assertRaises(ValueError):
                check_dual_monitor(log, secure)
        for log in (secure * 2, secure.replace(b"CPU 1", b"CPU 2"), secure + b"Secondary CPU 2 initializing"):
            with self.assertRaises(ValueError):
                check_dual_monitor(normal, log)

    def test_quad_monitor_requires_four_matching_cpus(self):
        normal = (b"psci: SMC Calling Convention v1.0\nsmp: Bringing up secondary CPUs ...\n"
                  b"smp: Brought up 1 node, 4 CPUs\noptee: initialized driver\n")
        secure = (b"Primary CPU switching to normal world boot\n"
                  b"Secondary CPU 1 initializing\nSecondary CPU 1 switching to normal world boot\n"
                  b"Secondary CPU 2 initializing\nSecondary CPU 2 switching to normal world boot\n"
                  b"Secondary CPU 3 initializing\nSecondary CPU 3 switching to normal world boot\n")
        check_dual_monitor(normal, secure, quad=True)
        bad_pairs = (
            (normal, secure.replace(b"Secondary CPU 3 switching to normal world boot\n", b"")),
            (normal, secure + b"Secondary CPU 4 initializing\nSecondary CPU 4 switching to normal world boot\n"),
            (normal, secure.replace(b"Secondary CPU 2 initializing", b"Secondary CPU 1 initializing")),
            (normal.replace(b"4 CPUs", b"3 CPUs"), secure),
        )
        for bad_normal, bad_secure in bad_pairs:
            with self.subTest(normal=bad_normal, secure=bad_secure), self.assertRaises(ValueError):
                check_dual_monitor(bad_normal, bad_secure, quad=True)

    @unittest.skipUnless(os.getenv("DUAL_SD_LOGS"), "needs the dual monitor SD logs")
    def test_dual_guest(self):
        logs = Path(os.environ["DUAL_SD_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        secure = (logs / "secure.log").read_bytes()
        check_dual_monitor(normal, secure)
        verify_slot_boot(normal, secure)

    @unittest.skipUnless(os.getenv("SD_DESKTOP_LOGS"), "needs the dual SD desktop run with VQ0 ROM 1")
    def test_dual_sd_desktop(self):
        self.check_sd_desktop(Path(os.environ["SD_DESKTOP_LOGS"]), quad=False)

    @unittest.skipUnless(os.getenv("QUAD_DESKTOP_LOGS"), "needs the quad SD desktop run with VQ0 ROM 1")
    def test_quad_sd_desktop(self):
        self.check_sd_desktop(Path(os.environ["QUAD_DESKTOP_LOGS"]), quad=True)

    def check_sd_desktop(self, logs, *, quad):
        from check_hci_vm import check_h5_android
        from check_sd_health import verify_sd_health
        from monitor_slot import check_compact_heap, check_media_process, check_single_queue, check_usb
        from sd_guard import verify
        from tee_image import verify_audio, verify_boot_completed, verify_desktop

        normal = (logs / "normal.log").read_bytes()
        secure = (logs / "secure.log").read_bytes()
        verify_slot_boot(normal, secure, h5_client=True, usb=True)
        check_dual_monitor(normal, secure, quad=quad)
        verify(normal, accepted=True, live=True)
        verify_h5(normal, vq0=True, rom=1)
        check_h5_android(normal)
        check_usb(normal)
        check_compact_heap(normal)
        check_single_queue(normal)
        verify_sd_health(normal)
        verify_boot_completed(normal, secure)
        verify_desktop(normal)
        verify_audio(normal)
        # Storage errors still fail the full --qemu-media-speed run.
        check_media_process(normal)

    def test_require_private_monitor_profile(self):
        options = dict(trust_gap=True, loader_args="android", stock_slot=["boot", "recovery", "parm"],
                       product=Path("."), qemu_monitor=["work", "aosp", "hal"])
        for bad in (dict(trust_gap=False), dict(loader_args="stock"), dict(stock_slot=None),
                    dict(product=None),
                    dict(tablet_system=Path(".")), dict(synthetic_sd=True), dict(qemu_vkms=Path("."))):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Android stock slot"):
                early(Path("."), **(options | bad))

    def test_stored_selector_needs_guard_and_shared_guest(self):
        required = dict(same_monitor=True, qemu_sd_guard=True, boot_cpu_only=True)
        for key in required:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "stored selector"):
                early(Path("."), selector_record=True, **(required | {key: False}))

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires private SD kernel tree")
    def test_dw_quad_monitor_cpu(self):
        from sd_boot import isolate_boot_cpu
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            shutil.copyfile(src, tree)
            isolate_boot_cpu(tree)
            args = "console=ttyGS0 maxcpus=0 nr_cpus=1"
            with self.assertRaisesRegex(ValueError, "four virtual DW CPUs"):
                prepare(tree, args, isolated=True, quad=True, dw_card=True)
            virt_psci_tree(tree, secure=True, isolated=True, quad=True)
            for i in range(4):
                self.assertEqual(subprocess.check_output(
                    ["fdtget", "-tu", tree, f"/cpus/cpu@{i}", "reg"]).strip(), str(i).encode())
            self.assertEqual(subprocess.check_output(["fdtget", "-ts", tree, "/psci", "method"]).strip(), b"smc")
            with self.assertRaisesRegex(ValueError, "four virtual DW CPUs"):
                prepare(tree, args, isolated=True, quad=True)
            with self.assertRaisesRegex(ValueError, "two virtual DW CPUs"):
                prepare(tree, args, isolated=True, dual=True, dw_card=True)
            result = prepare(tree, args, isolated=True, quad=True, dw_card=True, power_test=True)
            self.assertEqual([x for x in result.split() if x.startswith(("maxcpus=", "nr_cpus="))],
                             ["maxcpus=4", "nr_cpus=4"])

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires private SD kernel tree")
    def test_dw_dual_monitor_cpu(self):
        from sd_boot import isolate_boot_cpu
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            shutil.copyfile(src, tree)
            isolate_boot_cpu(tree)
            args = "console=ttyGS0 maxcpus=0 nr_cpus=1"
            with self.assertRaisesRegex(ValueError, "two virtual DW CPUs"):
                prepare(tree, args, isolated=True, dual=True, dw_card=True)
            virt_psci_tree(tree, secure=True, isolated=True)
            for path, key, expected in (("/psci", "method", "smc"), ("/cpus/cpu@0", "enable-method", "psci"),
                                        ("/cpus/cpu@1", "enable-method", "psci")):
                self.assertEqual(subprocess.check_output(["fdtget", "-ts", tree, path, key],
                                                         text=True).strip(), expected)
            with self.assertRaisesRegex(ValueError, "two virtual DW CPUs"):
                prepare(tree, args, isolated=True, dual=True)
            with self.assertRaisesRegex(ValueError, "CPU isolation"):
                prepare(tree, args + " nr_cpus=2", isolated=True, dual=True, dw_card=True)
            result = prepare(tree, args, isolated=True, dual=True, dw_card=True, power_test=True)
            self.assertEqual([x for x in result.split() if x.startswith(("maxcpus=", "nr_cpus="))],
                             ["maxcpus=2", "nr_cpus=2"])

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires private SD kernel tree")
    def test_isolated_monitor_cpu(self):
        from sd_boot import isolate_boot_cpu
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            shutil.copyfile(src, tree)
            with self.assertRaisesRegex(ValueError, "isolated boot CPU"):
                virt_psci_tree(tree, single=True, secure=True, isolated=True)
            isolate_boot_cpu(tree)
            virt_psci_tree(tree, single=True, secure=True, isolated=True)
            self.assertEqual(subprocess.check_output(["fdtget", "-l", tree, "/cpus"]).split(), [b"cpu@0"])
            args = prepare(tree, "console=ttyGS0 maxcpus=0 nr_cpus=1", isolated=True)
            self.assertIn("maxcpus=0", args.split())
            self.assertIn("nr_cpus=1", args.split())

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires private SD kernel tree")
    def test_temporary_monitor_devices(self):
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        original = src.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            args = prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4")
            self.assertIn("console=ttyAMA0,115200n8", args.split())
            self.assertIn("maxcpus=1", args.split())

            def get(option, *keys):
                return subprocess.check_output(["fdtget", option, tree, *keys], text=True).strip()

            self.assertEqual(get("-l", "/cpus"), "cpu@0")
            self.assertEqual(get("-tu", "/cpus/cpu@0", "reg"), "0")
            self.assertNotIn("psci", get("-l", "/").split())
            self.assertEqual(get("-ts", "/firmware/optee", "method"), "smc")
            self.assertEqual(get("-tx", "/uart@9000000", "reg"), "9000000 1000")
            for node in ("/mmc@10214000", "/i2c@2005a000"):
                self.assertEqual(get("-ts", node, "status"), "disabled")
            board = "polaroid,midb147pce51 rockchip,rk3126"
            self.assertEqual(get("-ts", "/", "compatible"), board)
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, secure=True)
            args = prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", dual=True)
            self.assertEqual([x for x in args.split() if x.startswith("maxcpus=")], ["maxcpus=2"])
            self.assertEqual(set(get("-l", "/cpus").split()), {"cpu@0", "cpu@1"})
            self.assertEqual(get("-ts", "/psci", "method"), "smc")
            self.assertEqual(get("-ts", "/cpus/cpu@1", "enable-method"), "psci")
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", radio=True)
            self.assertEqual(get("-ts", "/", "compatible"), board + " linux,dummy-virt")
            self.assertNotIn("h5-test", get("-l", "/").split())
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            with self.assertRaisesRegex(ValueError, "isolated DW guest"):
                prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", dw_card=True, power_test=True)
            with self.assertRaisesRegex(ValueError, "isolated DW guest"):
                prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=0 nr_cpus=1", isolated=True,
                        power_test=True)
            prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=0 nr_cpus=1", isolated=True,
                    dw_card=True, power_test=True)
            self.assertEqual(get("-ts", "/", "compatible"), board + " linux,dummy-virt")
            self.assertEqual(get("-ts", "/mmc@10214000", "status"), "okay")
            self.assertEqual(get("-ts", "/i2c@2005a000", "status"), "disabled")
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", radio=True, h5=True)
            self.assertEqual(get("-ts", "/h5-test/bluetooth", "compatible"), "realtek,rtl8723bs-bt")
            self.assertEqual(get("-tu", "/h5-test/bluetooth", "max-speed"), "1500000")
            self.assertEqual(get("-ts", "/serial@20064000", "status"), "disabled")
            self.assertNotIn("enable-gpios", get("-p", "/h5-test/bluetooth").split())
            self.assertNotIn("polaroid,emulate-vq0", get("-p", "/h5-test").split())
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", radio=True, h5=True, vq0=True)
            self.assertIn("polaroid,emulate-vq0", get("-p", "/h5-test").split())
            self.assertNotIn("polaroid,rom1", get("-p", "/h5-test").split())
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", radio=True, h5=True, vq0=True, rom=1)
            self.assertIn("polaroid,rom1", get("-p", "/h5-test").split())
        self.assertEqual(src.read_bytes(), original)

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires private SD kernel tree and dtc tools")
    def test_quad_psci_tree(self):
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        original = src.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "quad.dtb"
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, secure=True, quad=True)
            args = prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", quad=True)

            def get(option, *keys):
                return subprocess.check_output(["fdtget", option, tree, *keys], text=True).strip()

            self.assertEqual(set(get("-l", "/cpus").split()),
                             {"cpu@0", "cpu@1", "cpu@2", "cpu@3"})
            self.assertIn("maxcpus=4", args.split())
            self.assertEqual(get("-ts", "/psci", "method"), "smc")
            for cpu in range(1, 4):
                self.assertEqual(get("-tu", f"/cpus/cpu@{cpu}", "reg"), str(cpu))
                self.assertEqual(get("-ts", f"/cpus/cpu@{cpu}", "enable-method"), "psci")
        self.assertEqual(src.read_bytes(), original)

    @unittest.skipUnless(os.getenv("TEE_SLOT_LOGS"), "requires private SD monitor boot logs")
    def test_slot_log(self):
        logs = Path(os.environ["TEE_SLOT_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        secure = (logs / "secure.log").read_bytes()

        def validate(log):
            verify_handoff(log, split=True, ram_base=0x60000000, logo=True)
            verify_slot_boot(log, secure)

        validate(normal)
        for marker in (b"9dbfffff", b"9fc00000", b"69400000", b"nomap non-reusable",
                       b"Load bootconfig:", b"init: Boot device", b"mmcblk0: mmc0:",
                       b"mmcblk0p2", b"mmcblk0p4", b"target=/data,", b"init second stage started!"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                validate(normal.replace(marker, b"missing"))
        with self.assertRaises(ValueError):
            validate(normal + b"WARNING: bad device tree")
