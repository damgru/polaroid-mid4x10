"""No host Wi-Fi APIs. Use only a temporary file tree, synthetic packets and shell mocks."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from android.build_wifi_guest import SOURCE, build, host_tests


class GuestFixtureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.marker = self.root / "vendor/etc/wifi/mid4x10-vm-hwsim"
        self.marker.parent.mkdir(parents=True)
        self.marker.write_bytes(b"mid4x10-disposable-hwsim-v1\n")
        self.model = self.root / "sys/firmware/devicetree/base/model"
        self.model.parent.mkdir(parents=True)
        self.model.write_bytes(b"linux,dummy-virt\0")
        for i in range(2):
            (self.root / f"sys/class/ieee80211/phy{i}").mkdir(parents=True)
            (self.root / f"sys/devices/virtual/mac80211_hwsim/hwsim{i}/net/wlan{i}").mkdir(parents=True)

    def test_requires_matching_opt_in_and_paths(self):
        for name in ("ap", "lease", "join"):
            rc = (SOURCE / f"mid4x10-vm-{name}.rc").read_text().splitlines()
            self.assertIn("    disabled", rc)
            self.assertIn("    oneshot", rc)
            if name != "join":
                self.assertIn(f"/vendor/bin/hw/mid4x10-vm-{name}", rc[1].split())
        for name in ("guard.c", "mid4x10-vm-join.sh"):
            source = (SOURCE / name).read_text()
            self.assertIn("/vendor/etc/wifi/mid4x10-vm-hwsim", source)
            self.assertIn("mid4x10-disposable-hwsim-v1", source)

    def test_packets(self):
        host_tests()

    def test_guard(self):
        # Compile the same constructor against relative fixture paths, never the host sysfs.
        code = (SOURCE / "guard.c").read_text().replace('"/sys/', '"sys/').replace('"/vendor/', '"vendor/')
        binary = self.root / "guard_test"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-x", "c", "-", "-o", binary],
                       input=code + "\nint main(void) { return 0; }\n", text=True, check=True)

        def result(expected):
            self.assertEqual(subprocess.run([binary], cwd=self.root).returncode, expected)

        result(0)
        extra = self.root / "sys/class/ieee80211/phy2"
        extra.mkdir()
        result(72)
        extra.rmdir()
        (self.root / "sys/devices/virtual/mac80211_hwsim/hwsim1/net/wlan1").rmdir()
        result(72)
        self.model.write_bytes(b"other\0")
        result(71)
        self.marker.write_bytes(self.marker.read_bytes() + b"x")
        result(70)
        self.marker.unlink()
        result(70)

    def test_join(self):
        mocks = """
id() { if [ "$1" = -Z ]; then echo u:r:shell:s0; else echo 2000; fi; }
getprop() { echo 1; }
sleep() { echo "$1" >>sleeps; }
log() { echo "$*" >>calls; }
timeout() {
    shift 3
    case "$*" in
        'cmd wifi status')
            echo 'Wifi is enabled'
            if [ -e request ]; then
                echo 'Wifi is connected to "midlab"'
                echo 'WifiInfo: SSID: "midlab", BSSID: example, IP: /192.0.2.2, Security type: 0'
            else
                echo 'Wifi is not connected'
            fi ;;
        '/system/bin/mid4x10-vm-http6')
            echo peer-forward-present
            echo peer-http-verified ;;
        'cmd wifi start-scan') echo scan >>calls ;;
        'cmd wifi connect-network midlab open -r none') echo connect >>calls ;;
        'ping -n -I wlan0 -c 1 -W 8 -s 12 -p 4d494434 192.0.2.1')
            echo ping >>calls
            cat ../output
            [ ! -e ../failed ] ;;
        'dumpsys -t 45 network_stack')
            echo 'TEST CMD_STOP wlan0/-1 0 0 private'
            echo 'TEST CMD_START wlan0/3 0 0 private'
            echo 'TEST EVENT_PROVISIONING_TIMEOUT wlan1/3 0 0 private'
            echo 'TEST BAD_CMD_START wlan0/3 0 0 private'
            echo 'TEST EVENT_PROVISIONING_TIMEOUT wlan0/3 0 0 private'
            echo 'TEST CMD_PRE_DHCP_ACTION wlan0/3 0 0 private'
            [ ! -e ../failed ] ;;
        *) exit 20 ;;
    esac
}
"""
        data = (SOURCE / "mid4x10-vm-join.sh").read_text().replace("export PATH=/system/bin", mocks)
        for directory in ("sys", "vendor", "data"):
            data = data.replace(f"/{directory}/", f'"{self.root}"/{directory}/')
        (self.root / "data/local/tmp").mkdir(parents=True)
        folder = self.root / "data/local/tmp/mid4x10-vm-join"

        def run(expected, *args):
            self.assertEqual(subprocess.run(["sh", "-c", data, "join", *args], cwd=self.root,
                                            stderr=subprocess.DEVNULL).returncode, expected)

        third = self.root / "sys/class/ieee80211/phy2"
        third.mkdir()
        run(16)
        third.rmdir()
        marker = self.marker.read_bytes()
        self.marker.unlink()
        run(16)
        self.marker.write_bytes(marker)
        ok = "20 bytes from 192.0.2.1: icmp_seq=1 ttl=64 time=5.81 ms\n"
        for index, result in enumerate((ok, "", ok.replace(".2.1:", ".2.3:"), ok + "wrong data byte #8\n",
                                        ok.replace("seq=1", "seq=2"), ok.replace("ttl=64", "ttl=63"), ok)):
            (folder.parent / "output").write_text(result)
            if index == 6:
                (folder.parent / "failed").touch()
            run(0, *([] if index == 0 else ["--ipclient"]))
            events = folder / "ipclient.events"
            if index == 0:
                self.assertFalse(events.exists())
            elif index == 6:
                self.assertEqual(events.read_text(), "unavailable\n")
            else:
                self.assertEqual(events.read_text(), "CMD_STOP\nCMD_START\nEVENT_PROVISIONING_TIMEOUT\n"
                                                     "CMD_PRE_DHCP_ACTION\n")
            run(12)
            calls = "scan\nconnect\n-p i -t MidVmEcho wlan0-start\nping\n"
            if index == 0:
                calls += "-p i -t MidVmEcho wlan0-reply\n"
            self.assertEqual((folder / "calls").read_text(), calls)
            self.assertEqual((folder / "echo4").read_text(), "failed\n" if index else "replied\n")
            self.assertEqual((folder / "ipv4").read_text(), "assigned\n")
            self.assertEqual((folder / "state").read_text(), "associated\n")
            folder.rename(folder.with_name(f"attempt{index}"))

        (folder.parent / "failed").unlink()
        gate = folder.parent / "mid4x10-vm-check"
        gate.mkdir()
        (gate / "gate.ready").write_text("ready\n")
        for index, flags in enumerate((("--after-boot",), ("--http-peer",),
                                       ("--after-boot", "--http-peer"))):
            run(0, *flags)
            delays = (folder / "sleeps").read_text().splitlines()
            self.assertEqual(delays, ["8", "2"] if index == 2 else ["15", "8", "15"])
            http = folder / "http6.events"
            if index == 2:
                self.assertEqual(http.read_text(), "peer-forward-present\npeer-http-verified\n")
                self.assertIn("MidVmHTTP wlan0-verified", (folder / "calls").read_text())
            else:
                self.assertFalse(http.exists())
            folder.rename(folder.with_name(f"peer{index}"))

    def test_output_guard(self):
        aosp = self.root / "aosp"
        product = self.root / "out/target/product/mid4x10"
        aosp.mkdir()
        product.mkdir(parents=True)
        for target in (aosp / "stage", product / "stage", self.root / "out/stage"):
            with self.assertRaises(ValueError):
                build(aosp, product, target)
            self.assertFalse(target.exists())
        with self.assertRaises(FileExistsError):
            build(aosp, product, self.root)
