"""Regression checks for the optional Android Wi-Fi kernel profile and SD readback."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from itertools import product
from unittest.mock import patch

from check_stock import BOOT, PAGE
from check_wifi_sd import check_payload, main
from sd_boot import sd_bootconfig


class WifiSdTest(unittest.TestCase):
    def test_exact_kernel_and_ramdisk(self):
        uid = "12345678-9abc-4def-8123-456789abcdef"
        kernel, payload = b"kernel", b"guard and radio modules"
        blob = sd_bootconfig(payload, uid)
        slot = bytearray(BOOT)
        slot[:8] = b"ANDROID!"
        struct.pack_into("<III", slot, 8, len(kernel), 0, len(blob))
        struct.pack_into("<I", slot, 36, PAGE)
        slot[PAGE:PAGE + len(kernel)] = kernel
        slot[2 * PAGE:2 * PAGE + len(blob)] = blob
        check_payload(slot, kernel, payload, uid)
        for offset in (0, 8, 16, 36, PAGE, 2 * PAGE, 2 * PAGE + len(blob) - 1):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                bad = slot.copy()
                bad[offset] ^= 1
                check_payload(bad, kernel, payload, uid)

    def test_optional_driver_replays(self):
        modules = {"lib/modules/r8723bs.ko": b"wifi", "lib/modules/hci_uart.ko": b"uart",
                   "lib/modules/btrtl.ko": b"rtl"}
        with tempfile.TemporaryDirectory() as tmp:
            eth = Path(tmp) / "net/ethernet/eth.o"
            eth.parent.mkdir(parents=True)
            eth.touch()
            tty = Path(tmp) / "drivers/tty/serdev/serdev-ttyport.o"
            tty.parent.mkdir(parents=True)
            tty.touch()
            flags = (False, True)
            for h5, ack, disconnect, rejoin, mode, opmode, reserve, drain, worker in product(
                    (False, True, "readback", "linked"), flags, flags, flags, flags, flags, flags, flags, flags):
                argv = ["check_wifi_sd", "image", tmp, "product", "private"]
                if h5:
                    argv.append("--h5" if h5 is True else f"--h5-{h5}")
                if ack:
                    argv.append("--h5-ack")
                if disconnect:
                    argv.append("--disconnect")
                if rejoin:
                    argv.append("--rejoin")
                if mode:
                    argv.append("--wifi-mode")
                if opmode:
                    argv.append("--wifi-opmode")

                if reserve:
                    argv.append("--wifi-reserve")

                if drain:
                    argv.append("--wifi-drain")
                if worker:
                    argv.append("--wifi-worker")
                requires_reserve = reserve or drain or worker

                def inspect(command, *, cwd, env, check):
                    self.assertEqual(command.count("test_wifi_drain"), int(drain or worker))
                    self.assertEqual(env.get("WIFI_REQUIRE_WORKER"), "1" if worker else None)
                    self.assertEqual(env.get("WIFI_REQUIRE_RESERVE"), "1" if requires_reserve else None)
                    self.assertTrue(check)
                    self.assertEqual(Path(env["WIFI_ARM_MODULE"]).read_bytes(), b"wifi")
                    self.assertEqual("test_h5_power" in command, bool(h5 or ack))
                    self.assertEqual("test_btrtl_ack" in command, ack)
                    if ack:
                        self.assertEqual(Path(env["BTRTL_ARM_OBJECT"]).read_bytes(), b"rtl")
                    self.assertEqual("test_serdev_baud" in command, h5 in ("readback", "linked"))
                    self.assertEqual(env.get("H5_TTY_OBJECT"), str(tty) if h5 in ("readback", "linked") else None)
                    self.assertEqual(env.get("H5_LINKED_BUILD"), str(Path(tmp).resolve()) if h5 == "linked" else None)
                    self.assertEqual(command.count("test_wifi_disconnect"), int(disconnect or rejoin or mode or opmode or requires_reserve))
                    self.assertEqual(command.count("test_wifi_rejoin"), int(rejoin or mode or opmode or requires_reserve))
                    self.assertEqual(command.count("test_wifi_mode"), int(mode or opmode or requires_reserve))
                    self.assertEqual(command.count("test_wifi_opmode"), int(opmode or requires_reserve))
                    if h5 or ack:
                        self.assertEqual(env["H5_UART_CHECK"], "1")
                        self.assertEqual(Path(env["H5_ARM_OBJECT"]).read_bytes(), b"uart")

                with self.subTest(h5=h5, ack=ack, disconnect=disconnect, rejoin=rejoin, mode=mode,
                                  opmode=opmode, reserve=reserve, drain=drain, worker=worker), patch("sys.argv", argv), patch(
                        "check_wifi_sd.checked_modules", return_value=modules), patch(
                        "check_wifi_sd.subprocess.run", side_effect=inspect) as run, patch("builtins.print"):
                    main()
                    run.assert_called_once()

    def test_network_checks_follow_readback_and_stop_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            eth = build / "net/ethernet/eth.o"
            eth.parent.mkdir(parents=True)
            eth.touch()
            argv = ["check_wifi_sd", "--netd", "aosp", "image", tmp, "product", "private"]
            modules = {"lib/modules/r8723bs.ko": b"wifi"}
            with patch("sys.argv", argv), patch("check_wifi_sd.checked_modules", return_value=modules) as match, \
                    patch("check_wifi_sd.subprocess.run") as run, patch("builtins.print"):
                main()
                self.assertEqual(len(run.call_args_list), 4)
                self.assertTrue(all(call.kwargs["check"] for call in run.call_args_list))
                linked, idle, quota, drivers = [call.args[0] for call in run.call_args_list]
                self.assertEqual(linked[1:], ["android-network", build])
                self.assertEqual(idle[2].name, "idletimer.py")
                self.assertEqual(idle[3:], [Path("aosp"), Path("product"), build / "arch/arm/boot/zImage"])
                self.assertEqual(quota, idle[:3] + ["--quota2"] + idle[3:])
                self.assertIn("test_wifi_resume", drivers)
                run.reset_mock()
                match.side_effect = ValueError("inconsistent image")
                with self.assertRaises(ValueError):
                    main()
                run.assert_not_called()
                match.side_effect = None
                run.side_effect = [None, subprocess.CalledProcessError(1, idle)]
                with self.assertRaises(subprocess.CalledProcessError):
                    main()
                self.assertEqual(run.call_count, 2)

    def test_build_rejects_incompatible_inputs_before_copy(self):
        script = Path(__file__).resolve().parent / "kernel/build-sd.sh"
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "linux"
            out = Path(tmp) / "out"
            drm = src / "drivers/gpu/drm/rockchip"
            drm.mkdir(parents=True)
            (drm / "rockchip_lvds.c").write_text("polaroid,midb147pce51")
            (drm / "rockchip_drm_vop.c").write_text("VOP_REG_SET(vop, output, axi_mmu_en, !!priv->domain)")
            for args, reason in ((["--netd", tmp], "radio profile"),
                                 (["--radio-touch", "--netd", tmp], "ACK quota2")):
                result = subprocess.run([script, *args, "--android", src, out],
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(reason, result.stderr)
                self.assertFalse(out.exists())
                self.assertFalse(Path(f"{out}.radio-touch-linux").exists())
            for prefix in ("--wifi", "--radio", "--radio-touch"):
                for profile, reason in (("--network", "non-VM Android"), ("--android", "sha256sum")):
                    with self.subTest(prefix=prefix, profile=profile):
                        result = subprocess.run([script, prefix, profile, src, out],
                                                text=True, capture_output=True)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(reason, result.stderr)
                        self.assertFalse(out.exists())
                        self.assertFalse(Path(f"{out}.{prefix[2:]}-linux").exists())
