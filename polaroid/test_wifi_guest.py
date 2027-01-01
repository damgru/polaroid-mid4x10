"""Synthetic ARM Android 17 threadtime/usec/uid evidence for the isolated guest."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from check_wifi_guest import (after_boot, assess, default_mac80211, ipclient_status, isolated_renderer, link_samples, link_window,
                              media_launch, netd_alerts, no_iwifi_branch, peer_audio_services, peer_memfd, peer_range)
from test_wifi import CONSOLE, LOG, STAMP


AP = b"init: ... started service 'mid4x10-vm-ap' has pid 905\n"
LEASE = b"init: ... started service 'mid4x10-vm-lease' has pid 906\n"
JOIN = b"init: ... started service 'mid4x10-vm-join' has pid 907\n"
END = b"init: Service 'mid4x10-vm-join' (pid 907) exited with status 0 oneshot service took 120s\n"
BOOT = CONSOLE + AP + JOIN + LEASE + END
AMS = STAMP + b"1000 680 765 I "
START = (AMS + b"am_proc_start: [0,1278,1073,com.android.networkstack.process,bound-service,"
         b"{com.android.networkstack/com.android.server.NetworkStackService}]\n")
BOUND = AMS + b"am_proc_bound: [0,1278,com.android.networkstack.process]\n"
BSS = STAMP + b"wifi 904 904 D wpa_supplicant: wlan0: BSS: Add new id 0 BSSID example SSID 'midlab' freq 2412\n"
WPA = STAMP + b"wifi 904 904 I wpa_supplicant: wlan0: CTRL-EVENT-"
LINK = WPA + b"CONNECTED - Connection to example completed [id=0 id_str=%5C%22midlab%5C%22NONE%22]\n"
THREAD = STAMP + b"1073 1278 1682 D "
DHCP = THREAD + b"DhcpClient: "
IP = THREAD + b"IpClient/wlan0: "
PARAMS = b"android.net.DhcpResults@abc DHCP server /192.0.2.1 Vendor info null lease 3600 seconds Servername null\n"
DISCOVER = DHCP + b"Broadcasting DHCPDISCOVER\n"
OFFER = DHCP + b"Got pending lease: " + PARAMS
REQUEST = DHCP + b"Broadcasting DHCPREQUEST ciaddr=0.0.0.0 request=192.0.2.2 serverid=192.0.2.1\n"
ACK = DHCP + b"Confirmed lease: " + PARAMS
ADDR = IP + b"addressUpdated: 192.0.2.2/24 on ifindex 3 flags 0x00000080 scope 0\n"
CLIENT = STAMP + b"1000 680 963 D WifiClientModeImpl[992157:wlan0]: "
LINK_IP = CLIENT + b"link address 192.0.2.2/24\n"
STATE = CLIENT + b"Enter ConnectedState mScreenOn=true\n"
RESULT = DISCOVER + OFFER + REQUEST + ACK + LINK_IP + ADDR + STATE
CACHE = (DHCP + b"l2key: W0123456789abcdef lease address: /192.0.2.2 lease expiry: 1700003600000 "
         b"current time: 1700000000000\n")
REBOOT = REQUEST.replace(b"serverid=192.0.2.1", b"serverid=null")
PACKET = (DHCP + b"Received packet: 02:00:00:00:00:00 ACK: your new IP /192.0.2.2, netmask /255.255.255.0, "
          b"gateways [/192.0.2.1] DNS servers: /192.0.2.1 , lease time 3600, domain null\n")
RENEWED = CACHE + REBOOT + PACKET + ACK + ADDR + LINK_IP + STATE
GOOD = LOG + START + BOUND + BSS + LINK + RESULT


class GuestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name, value in (("request", "0"), ("state", "associated"), ("ipv4", "assigned")):
            (self.root / name).write_text(value + "\n")

    def valid(self, log=GOOD, console=BOOT):
        return all(assess(console, log, self.root).values())

    def test_wpa2_requires_matching_profile_and_ccmp(self):
        ap = b"02:00:00:00:01:00"
        header = STAMP + b"wifi 904 904 I wpa_supplicant: wlan0: "
        associated = header + b"Associated with " + ap + b"\n"
        rsn = header + b"RSN: RX message 3 of 4-Way Handshake from " + ap + b" (ver=2)\n"
        keys = header + b"WPA: Key negotiation completed with " + ap + b" [PTK=CCMP GTK=CCMP]\n"
        connected = LINK.replace(b"NONE", b"WPA_PSK").replace(b"example", ap)
        prefix = LOG + START + BOUND + BSS.replace(b"example", ap)

        def valid(events):
            return all(assess(BOOT, prefix + events + RESULT, self.root, wpa2=True).values())

        secure = associated + rsn + keys + connected
        self.assertTrue(valid(secure))
        self.assertFalse(self.valid(prefix + secure + RESULT))
        self.assertFalse(all(assess(BOOT, GOOD, self.root, wpa2=True).values()))
        for bad in (keys + associated + rsn + connected, associated + rsn + connected,
                    associated + keys + connected, secure.replace(b"RSN:", b"WPA:"),
                    secure.replace(b"(ver=2)", b"(ver=1)"),
                    rsn + WPA + b"DISCONNECTED reason=3\n" + associated + keys + connected,
                    associated + rsn + keys.replace(ap, b"example") + connected,
                    associated + rsn + keys.replace(b"904 904", b"905 904") + connected,
                    associated + rsn + keys + WPA + b"DISCONNECTED reason=3\n" + connected,
                    secure + connected, secure.replace(b"WPA_PSK", b"NONE"),
                    secure.replace(b"PTK=CCMP", b"PTK=TKIP"), secure.replace(b"GTK=CCMP", b"GTK=TKIP")):
            self.assertFalse(valid(bad))
        console, trace = self.root / "console", self.root / "capture"
        console.write_bytes(BOOT)
        trace.write_bytes(prefix + secure + RESULT)
        script = Path(__file__).with_name("check_wifi_guest.py")
        for flags, code in (([], 2), (["--wpa2"], 0)):
            result = subprocess.run([sys.executable, "-B", script, *flags, console, self.root, trace],
                                    capture_output=True)
            self.assertEqual(result.returncode, code)

    def test_reconfirm(self):
        def valid(result):
            log = GOOD.replace(RESULT, result)
            return all(assess(BOOT, log, self.root, reconfirm=True).values())

        self.assertTrue(valid(RENEWED))
        self.assertTrue(valid(RESULT + WPA + b"DISCONNECTED reason=3\n" + LINK + RENEWED))
        self.assertFalse(valid(RESULT))
        self.assertFalse(self.valid(GOOD.replace(RESULT, RENEWED)))
        for row in RENEWED.splitlines(True):
            self.assertFalse(valid(RENEWED.replace(row, b"")))
        for row in (CACHE, REBOOT, PACKET, ACK, ADDR):
            for old, new in ((b"1073", b"1000"), (b"1278", b"1279"), (b"1682", b"1683")):
                self.assertFalse(valid(RENEWED.replace(row, row.replace(old, new))))
        for old, new in (
                (b"1700003600000", b"1700000000000"), (b"1700003600000", b"1699999999999"),
                (b"1700003600000", b"1700003600001"), (b"address: /192.0.2.2", b"address: /192.0.2.3"),
                (CACHE, DISCOVER + CACHE), (REBOOT, REQUEST), (REBOOT, REBOOT + OFFER),
                (REBOOT + PACKET, PACKET + REBOOT), (PACKET + ACK, ACK + PACKET),
                (b"ACK:", b"NAK:"), (b"02:00:", b"02:01:"), (b"new IP /192.0.2.2", b"new IP /192.0.2.3"),
                (b"255.255.255.0", b"255.255.0.0"), (b"lease time 3600", b"lease time 600"),
                (b"DNS servers: /192.0.2.1", b"DNS servers: /192.0.2.9"),
                (ACK, OFFER), (STATE, STATE + LINK), (STATE, STATE + DHCP + b"doQuit\n"),
                (STATE, STATE + CLIENT + b"Enter DisconnectedState screenOn=true\n"),
                (STATE, STATE + ADDR.replace(b"Updated", b"Removed"))):
            with self.subTest(old=old, new=new):
                self.assertFalse(valid(RENEWED.replace(old, new)))

    def test_quiet_boot(self):
        shell = STAMP + b"shell 345 345 I MidWifiGate: "
        finish = AMS + b"UserController: Finished processing BOOT_COMPLETED for u0\n"
        ready = shell + b"u0-broadcast-finished\n" + shell + b"cpu-idle-ready\n"
        enable = AMS + b"WifiService: setWifiEnabled package=com.android.shell uid=2000 enable=true\n"
        connect = (shell + b"connect-request\n" + AMS
                   + b"WifiService: connect uid=2000 uidToUse=2000 packageNameToUse=com.android.shell\n")
        log = GOOD.replace(LINK, finish + ready + enable + connect + LINK)
        path = self.root / "gate.events"
        events = (b"10.00 service-start\n20.00 broadcast-observed\n30.00 idle=15 total=100\n"
                  b"40.00 idle=20 total=100\n41.00 cpu-idle-ready\n42.00 enable-request\n43.00 enable-exit=0\n")
        path.write_bytes(events)
        for key, value in (("gate.ready", "ready"), ("enable.rc", "0")):
            self.assertFalse(after_boot(BOOT, log, self.root))
            (self.root / key).write_text(value + "\n")
        self.assertTrue(after_boot(BOOT, log + b"--comments=app-name:org.mid4x10.webprobe,", self.root))
        for bad in (log.replace(ready, b""), log + enable, log.replace(finish + ready, ready + finish),
                    log.replace(connect, b""), log + b"am_proc_start: [0,5,1000,org.mid4x10.webprobe,activity]",
                    log + b" I MidWebProbe: START", log.replace(DISCOVER, b"")):
            self.assertFalse(after_boot(BOOT, bad, self.root))
        self.assertFalse(after_boot(BOOT + b"started service 'mid4x10-audio-test'", log, self.root))
        for bad in (events.replace(b"idle=15", b"idle=14"), events.replace(b"40.00", b"30.01"),
                    events.replace(b"total=100", b"total=0"), events.replace(b"43.00", b"39.00")):
            path.write_bytes(bad)
            self.assertFalse(after_boot(BOOT, log, self.root))

    def test_echo(self):
        start = STAMP + b"shell 3011 3011 I MidVmEcho: wlan0-start\n"
        reply = STAMP + b"2000 3015 3015 I MidVmEcho: wlan0-reply\n"
        pair = start + reply

        def valid(log, reconfirm=False):
            return all(assess(BOOT, log, self.root, reconfirm=reconfirm, echo=True).values())

        path = self.root / "echo4"
        self.assertFalse(valid(GOOD + pair))
        path.write_bytes(b"failed\n")
        self.assertFalse(valid(GOOD + pair))
        self.assertTrue(self.valid())
        path.write_bytes(b"replied\n")
        self.assertTrue(valid(GOOD + pair))
        self.assertTrue(valid(GOOD.replace(RESULT, RENEWED) + pair, True))
        for suffix in (b"", start, reply, reply + start, pair * 2, pair.replace(b"2000", b"1000"),
                       pair.replace(b"wlan0", b"wlan1"), pair + DHCP + b"doQuit\n", pair + LINK):
            self.assertFalse(valid(GOOD + suffix))
        self.assertFalse(valid(GOOD.replace(STATE, pair + STATE)))
        self.assertFalse(valid(GOOD + pair + LINK + RESULT))

    def test_default_mac80211(self):
        load = b"[    1.579634] init: Loading module /lib/modules/mac80211.ko with args ''\r\n"
        radio = b"init: Loaded kernel module /lib/modules/mac80211_hwsim.ko\n"
        stages = (b"init: Loaded kernel module /lib/modules/ccm.ko\n"
                  b"init: Loaded kernel module /lib/modules/libarc4.ko\n" + load +
                  b"init: Loaded kernel module /lib/modules/mac80211.ko\n"
                  b"init: Loading module /lib/modules/mac80211_hwsim.ko with args 'radios=2'\n"
                  + radio + b"init: Switching root to '/system'\n")
        good = BOOT.replace(radio, stages)
        self.assertTrue(default_mac80211(good))
        loaded = b"init: Loaded kernel module /lib/modules/mac80211.ko\n"
        self.assertTrue(default_mac80211(good.replace(loaded, b"[    1.736726] " + loaded.rstrip() + b"\r\n")))
        alternate = load.replace(b"/lib/", b"/vendor/lib/").replace(b"args ''", b"args 'probe_wait_ms=3000'")
        other = loaded.replace(b"/lib/", b"/vendor/lib/")
        changed = good.replace(b"args ''", b"args 'probe_wait_ms=3000'")
        for bad in (BOOT, changed, good + load, good.replace(load, b""),
                    good.replace(load, b"echo " + load), good.replace(load, b"") + load,
                    good.replace(load, alternate + other + load), good + alternate, good + other,
                    good + b"insmod /lib/modules/mac80211.ko probe_wait_ms=3000\n",
                    good.replace(loaded, b"echo " + loaded),
                    good.replace(loaded, loaded.rstrip() + b".failed\n"),
                    good.replace(b"args ''", b"args ''extra"),
                    good.replace(b"console=", b"mac80211.beacon-loss-count=50 console="),
                    good.replace(b"console=", b"mac80211.max_probe_tries=12 console="),
                    good.replace(b"console=", b"mac80211.max-nullfunc-tries=10 console="),
                    good.replace(b"console=", b"mac80211.probe_wait_ms=15000 console=")):
            self.assertFalse(default_mac80211(bad))
        console, trace = self.root / "console", self.root / "logcat"
        trace.write_bytes(GOOD)
        script = Path(__file__).with_name("check_wifi_guest.py")
        for data, code in ((good, 0), (changed, 2)):
            console.write_bytes(data)
            result = subprocess.run([sys.executable, "-B", script, "--default-mac80211",
                                     console, self.root, trace], capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertIn(b"default_mac80211", result.stdout)

    def test_netd_alerts(self):
        root = STAMP + b"root 363 393 "
        alert = root + b"I netd    : bandwidthSetGlobalAlert(2097152) <169.54ms>\n"
        refresh = alert.replace(b".942098", b".942099")
        timer = root + b"I netd    : idletimerAddInterface(wlan0, 15, 100) <218.45ms>\n"
        good = alert + refresh + timer
        self.assertTrue(netd_alerts(good))
        self.assertTrue(netd_alerts(good.replace(b"root", b"0")))
        assign = root + b"I netd    : networkAddInterface(101, wlan0) <495.60ms>\n"
        dynamic = alert + refresh + assign + timer.replace(b"100)", b"101)")
        self.assertTrue(netd_alerts(dynamic))
        for bad in (assign + good, good + assign, dynamic.replace(assign, b""),
                    dynamic.replace(assign, assign.replace(b"363", b"364")),
                    dynamic.replace(assign, assign.replace(b"root", b"shell")),
                    dynamic.replace(assign, assign.replace(b"wlan0", b"wlan1")),
                    dynamic.replace(assign, assign.replace(b" <", b" -> failure <")),
                    dynamic.replace(b"101", b"99999"), dynamic.replace(b"15, 101", b"10, 101")):
            self.assertFalse(netd_alerts(bad))
        for bad in (alert + timer, alert * 2 + timer, alert + refresh,
                    alert + refresh + timer.replace(b"363", b"364"),
                    good.replace(b"wlan0", b"wlan1"), good.replace(b"15, 100", b"15, 101"),
                    good.replace(b"2097152", b"1024"), good.replace(b"root", b"shell"),
                    good + alert.replace(b" <", b" -> ServiceSpecificException(121) <"),
                    good + timer.replace(b" <", b" -> ServiceSpecificException(2) <"),
                    good + root + b"E IptablesRestoreController: Warning: Extension quota2 is not supported\n",
                    good + root + b"W Netd    : Unable to open qlog quota socket\n"):
            self.assertFalse(netd_alerts(bad))

        console, trace = self.root / "console", self.root / "logcat"
        console.write_bytes(BOOT)
        script = Path(__file__).with_name("check_wifi_guest.py")
        for extra, code in ((good, 0), (b"", 2)):
            trace.write_bytes(GOOD + extra)
            result = subprocess.run([sys.executable, "-B", script, "--netd-alerts", console,
                                     self.root, trace], capture_output=True)
            self.assertEqual(result.returncode, code)
            self.assertIn(b"netd_alerts", result.stdout)

    def test_media_after_http_only(self):
        shell = STAMP + b"shell 3016 3016 I "
        verified = shell + b"MidVmHTTP: wlan0-verified\n"
        permission = shell + b"MidVmMedia: permission-granted\n"
        start = shell + b"VMcheck : starting web video probe after BOOT_COMPLETED\n"
        self.assertEqual(media_launch(verified + permission + start), len(verified + permission))
        for bad in (start, start + verified + permission, permission + verified + start,
                    verified + permission + start * 2, verified + start,
                    verified + permission + start.replace(b"shell", b"1000")):
            self.assertIsNone(media_launch(bad))

    def test_isolated_renderer(self):
        service = b"org.chromium.content.app.SandboxedProcessService1:0"
        child = b"com.android.webview:sandboxed_process1:" + service
        start = (AMS + b"am_proc_start: [0,2470,99000," + child
                 + b",bound-service,{org.mid4x10.webprobe/" + service + b"}]\n")
        bound = AMS + b"am_proc_bound: [0,2470," + child + b"]\n"
        main = STAMP + b"99000 2470 2470 I "
        created = main + b"cr_ChildProcessService: Creating new ChildProcessService pid=2470\n"
        good = start + bound + created
        denial = b"avc:  denied  { find } for pid=2470 uid=99000 name=content_capture "
        self.assertTrue(isolated_renderer(b"", good))
        self.assertFalse(isolated_renderer(denial, good))
        for bad in (good + denial, b"", start + created + bound, start + created, good * 2,
                    good.replace(b"webprobe", b"unrelated"), good.replace(b"99000", b"10047"),
                    good.replace(b"pid=2470", b"pid=2471"), good.replace(b"2470", b"2471", 1),
                    good + main + b"service_manager_slow: [107,content_capture]\n"):
            self.assertFalse(isolated_renderer(b"", bad))

    def test_peer_audio_services(self):
        names = (b"audioserver", b"vendor.audio-hal-aidl", b"vendor.audio-effect-hal-aidl")
        rows = [b"init: ... started service '%s' has pid %d\n" % (name, pid)
                for pid, name in enumerate(names, 380)]
        console = b"".join(rows)
        self.assertTrue(peer_audio_services(console, b""))
        for name, row in zip(names, rows):
            self.assertFalse(peer_audio_services(console + row, b""))
            self.assertFalse(peer_audio_services(console.replace(row, b""), b""))
            self.assertFalse(peer_audio_services(console + b"init: Service '%s' (pid 380) received SIGABRT" % name, b""))
        self.assertFalse(peer_audio_services(console.replace(b"382", b"381"), b""))
        for error in (b"TimeCheck timeout for IAudioPolicyService::listAudioPorts",
                      b"audioserver_binder_timeout: IAudioPolicyService::listAudioPorts"):
            self.assertFalse(peer_audio_services(console, error))
            self.assertFalse(peer_audio_services(console + error, b""))

    def test_peer_memfd(self):
        cap = b"[ 10.1] SELinux:  policy capability memfd_class=1\r\n"
        self.assertTrue(peer_memfd(cap, b""))
        for bad in (b"", cap * 2, cap.replace(b"=1", b"=0"), cap + cap.replace(b"=1", b"=0")):
            self.assertFalse(peer_memfd(bad, b""))
        for context in (b"object_r:audioserver_tmpfs:s0 tclass=file", b"r:audioserver:s0 tclass=memfd_file"):
            denial = (b"avc:  denied  { write } for scontext=u:r:untrusted_app:s0:c47,c256 "
                      b"tcontext=u:" + context + b" permissive=0\n")
            self.assertFalse(peer_memfd(cap + denial, b""))
            self.assertFalse(peer_memfd(cap, denial))

    def test_peer_range_is_independent_of_playback(self):
        shell = STAMP + b"shell 3016 3016 I "
        worker = STAMP + b"10047 2709 2781 I MidVideoDiag: PEER_RANGE_"
        log = (shell + b"MidVmMedia: home-focused\n" + shell + b"MidWifiGate: connect-request\n"
               + shell + b"MidVmHTTP: wlan0-verified\n" + shell + b"MidVmMedia: permission-granted\n"
               + shell + b"VMcheck : starting web video probe after BOOT_COMPLETED\n"
               + AMS + b"am_proc_start: [0,2709,10047,org.mid4x10.webprobe,top-activity]\n"
               + worker + b"START\n" + worker + b"EBML\n")
        peer = (b"PEER134 listening\nPEER134 exact request and reply\nPEER134 media listening\n"
                b"MEDIA accepted\nMEDIA source-ok\nMEDIA headers\nMEDIA reply-206\nMEDIA partial-body\n")
        self.assertTrue(peer_range(log, peer))
        marker = shell + b"MidVmMedia: cache-limit-8\n"
        limited = log.replace(shell + b"MidWifiGate", marker + shell + b"MidWifiGate")
        self.assertTrue(peer_range(limited, peer, cache_limit=True))
        for bad in (log, marker + log, log + marker, limited + marker,
                    limited.replace(b"limit-8", b"limit-80"),
                    limited.replace(marker, marker.replace(b"shell", b"10047"))):
            self.assertFalse(peer_range(bad, peer, cache_limit=True))
        for bad in (log * 2, log.replace(b"EBML", b"ERROR"), log.replace(b"home-focused", b"home-unconfirmed"),
                    log.replace(b"2781", b"2709"), log.replace(b"2781", b"2782", 1),
                    log.replace(b"10047", b"10001", 1), log.replace(b"connect-request", b"other")):
            self.assertFalse(peer_range(bad, peer))
        for bad in (b"", peer.replace(b"206", b"200"), peer.replace(b"partial-body", b"write-failed")):
            self.assertFalse(peer_range(log, bad))

    def test_link_window(self):
        reply = GOOD + STAMP + b"shell 3016 3016 I MidVmHTTP: wlan0-verified\n"
        start = datetime.strptime("2000-" + STAMP.decode().strip(), "%Y-%m-%d %H:%M:%S.%f")
        def poll(seconds):
            when = (start + timedelta(seconds=seconds)).strftime("%m-%d %H:%M:%S.%f  ").encode()
            return (when + b'1000 680 981 D WifiScoreCard: BSSID update SIGNAL_POLL ID: 123 SSID: "midlab", '
                    b'BSSID: 02:00:00:00:01:00, MAC: <none>, IP: /192.0.2.2, Security type: 0, '
                    b'Supplicant state: COMPLETED, Wi-Fi standard: 11n\n')
        rows = b"".join(poll(s) for s in range(15, 301, 15))
        self.assertTrue(link_window(reply + rows))
        self.assertEqual(link_samples(reply + rows), (20, timedelta(minutes=5), timedelta(seconds=15)))
        self.assertEqual(link_samples(reply + poll(3) + poll(5)),
                         (2, timedelta(seconds=5), timedelta(seconds=3)))
        self.assertIsNone(link_samples(reply + poll(16)))
        protected = rows.replace(b"Security type: 0", b"Security type: 2")
        self.assertTrue(link_window(reply + protected, wpa2=True))
        self.assertFalse(link_window(reply + protected))
        self.assertFalse(link_window(reply + rows, wpa2=True))
        self.assertFalse(link_window(reply + protected.replace(b"type: 2", b"type: 0", 1), wpa2=True))
        for bad in (b"", rows[:-len(poll(300))], rows.replace(poll(30), b""),
                    rows + WPA + b"DISCONNECTED\n", rows + WPA + b"CONNECTED\n",
                    rows + poll(299), rows + poll(301).replace(b"COMPLETED", b"DISCONNECTED")):
            self.assertFalse(link_window(reply + bad))
        for field in (b"680", b"ID: 123", b"midlab", b"02:00:00:00:01:00", b"192.0.2.2", b"COMPLETED"):
            self.assertFalse(link_window(reply + rows.replace(poll(30), poll(30).replace(field, b"999"))))

    def test_http_peer(self):
        console, log, proof = [self.root / n for n in ("console", "log", "peer.proof")]
        console.write_bytes(BOOT)
        start = STAMP + b"shell 3011 3011 I MidVmEcho: wlan0-start\n"
        reply = STAMP + b"2000 3015 3015 I MidVmEcho: wlan0-reply\n"
        http = STAMP + b"shell 3016 3016 I MidVmHTTP: wlan0-verified\n"
        events = self.root / "http6.events"
        events.write_bytes(b"peer-forward-present\npeer-http-verified\n")
        proof.write_bytes(b"peer-listening\npeer-replied\n")
        script = Path(__file__).with_name("check_wifi_guest.py")

        def valid(payload=GOOD + start + reply + http):
            log.write_bytes(payload)
            result = subprocess.run([sys.executable, "-B", script, "--http-peer", proof,
                                     console, self.root, log], capture_output=True)
            self.assertIn(result.returncode, (0, 2))
            self.assertIn(b"peer_http", result.stdout)
            return result.returncode == 0

        self.assertFalse(valid())
        (self.root / "echo4").write_bytes(b"replied\n")
        self.assertTrue(valid())
        for bad in (start + http + reply, start + reply, start + reply + http * 2,
                    start + reply + http.replace(b"shell", b"1000")):
            self.assertFalse(valid(GOOD + bad))
        self.assertFalse(valid(start + reply + GOOD + http))
        for path in (events, proof):
            original = path.read_bytes()
            path.write_bytes(original + b"failed\n")
            self.assertFalse(valid())
            path.unlink()
            self.assertFalse(valid())
            path.write_bytes(original)

    def test_complete_ordered(self):
        self.assertTrue(self.valid())
        self.assertTrue(self.valid(GOOD.replace(DISCOVER, DISCOVER * 2).replace(REQUEST, REQUEST * 2),
                                   CONSOLE + AP + LEASE + JOIN + END))
        self.assertTrue(self.valid(GOOD.replace(b"\n", b"\r\n"), BOOT.replace(b"\n", b"\r\n")))

    def test_missing_and_reordered(self):
        for row in GOOD.splitlines(True):
            with self.subTest(row=row):
                self.assertFalse(self.valid(GOOD.replace(row, b"")))
        for first, second in ((START, BOUND), (LINK, DISCOVER), (DISCOVER, OFFER), (OFFER, REQUEST),
                              (REQUEST, ACK), (ACK, LINK_IP)):
            self.assertFalse(self.valid(GOOD.replace(first + second, second + first)))
        for tail in (DISCOVER, OFFER, REQUEST):
            self.assertFalse(self.valid(GOOD[:GOOD.index(tail) + len(tail)]))

    def test_wrong_identity_or_lease(self):
        for row, before, after in (
            (START, b"680", b"689"), (BOUND, b"1278", b"1279"), (LINK, b"midlab", b"midlab2"),
            (BSS, b"example", b"other"), (BSS, b"2412", b"2462"),
            (LINK, b"904", b"903"), (LINK, b"wlan0", b"wlan1"), (OFFER, b"1073", b"1000"),
            (REQUEST, b".2.2 ", b".2.20 "), (ACK, b"1278", b"1279"), (ACK, b"1682", b"1683"),
            (ACK, b".2.1 ", b".2.11 "), (ACK, b"3600", b"36000"), (ACK, b"Confirmed", b"Got pending"),
            (ADDR, b".2.2/", b".2.20/"), (ADDR, b"/24", b"/16"), (ADDR, b"wlan0", b"wlan1"),
            (ADDR, b"1682", b"1683"), (STATE, b"992157", b"992158"),
            (STATE, b"963", b"966"), (LINK_IP, b"wlan0", b"wlan1"),
            (LINK_IP, b".2.2/", b".2.21/")):
            with self.subTest(before=before):
                self.assertFalse(self.valid(GOOD.replace(row, row.replace(before, after))))

    def test_stale(self):
        for bad in (START, LINK, CLIENT + b"Enter DisconnectedState screenOn=true\n",
                     WPA + b"DISCONNECTED reason=3\n", DHCP + b"doQuit\n",
                    DHCP + b"Lease expired!\n", ADDR.replace(b"Updated", b"Removed"),
                    IP + b"interfaceLinkStateChanged: ifindex 3 down\n",
                    AMS + b"am_proc_died: [0,1278,com.android.networkstack.process,0]\n"):
            with self.subTest(bad=bad):
                self.assertFalse(self.valid(GOOD + bad))

    def test_second_attempt(self):
        failed = LINK + DHCP + b"doQuit\n" + WPA + b"DISCONNECTED reason=3\n"
        self.assertTrue(self.valid(GOOD.replace(LINK, failed + LINK)))
        self.assertFalse(self.valid(GOOD + failed + LINK + STATE))
        self.assertTrue(self.valid(GOOD.replace(b"mScreenOn=true", b"mScreenOn=false")))

    def test_init(self):
        for row in (AP, LEASE, JOIN, END):
            self.assertFalse(self.valid(console=BOOT.replace(row, b"")))
            self.assertFalse(self.valid(console=BOOT + row))
        for bad in (END + BOOT.removesuffix(END), BOOT.replace(b"pid 907", b"pid 905"), BOOT.replace(b"status 0", b"status 15"),
                    BOOT + b"init: Service 'mid4x10-vm-lease' (pid 906) exited with status 3",
                    BOOT + b"init: Sending SIGKILL to service 'mid4x10-vm-ap' (pid 905)"):
            self.assertFalse(self.valid(console=bad))

    def test_marker(self):
        for name in ("request", "state", "ipv4"):
            path = self.root / name
            ok = path.read_bytes()
            path.unlink()
            self.assertFalse(self.valid())
            path.write_bytes(ok + b"extra")
            self.assertFalse(self.valid())
            path.write_bytes(ok)

    def test_symlink_marker(self):
        path = self.root / "ipv4"
        other = self.root / "other"
        path.rename(other)
        path.symlink_to(other)
        self.assertFalse(self.valid())

    def test_ipclient(self):
        console, log, events = [self.root / n for n in ("console", "log", "ipclient.events")]
        console.write_bytes(BOOT)
        script = Path(__file__).with_name("check_wifi_guest.py")

        def check(status, code=2):
            result = subprocess.run([sys.executable, "-B", script, "--ipclient", console, self.root, log],
                                    capture_output=True)
            self.assertEqual(result.returncode, code)
            self.assertIn(b"IpClient: " + status + b"\n", result.stdout)
            self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)

        log.write_bytes(GOOD)
        check(b"dhcp-confirmed", 0)
        log.write_bytes(LOG + START + BOUND + BSS + LINK)
        (self.root / "ipv4").unlink()
        check(b"inconclusive")
        sample = b"CMD_STOP\n" * 3 + b"CMD_START\nEVENT_PROVISIONING_TIMEOUT\n" + b"CMD_PRE_DHCP_ACTION\n" * 2
        events.write_bytes(sample)
        check(b"timeout-before-pre-dhcp")
        log.write_bytes(b"partial\n")
        check(b"inconclusive")
        for data in (b"", b"unavailable\n", sample[:-1], sample + b"private-sentinel\n", sample * 2,
                     sample + b"CMD_STOP\n", sample + b"CMD_POST_DHCP_ACTION\n",
                     sample.replace(b"CMD_START\n", b""), sample.replace(b"CMD_START\n", b"CMD_START\nCMD_PRE_DHCP_ACTION\n")):
            events.write_bytes(data)
            self.assertEqual(ipclient_status(self.root, assess(BOOT, LOG + START + BOUND + BSS + LINK, self.root)),
                             "inconclusive")
        events.unlink()
        events.symlink_to(log)
        log.write_bytes(sample)
        self.assertEqual(ipclient_status(self.root, assess(BOOT, LOG + START + BOUND + BSS + LINK, self.root)),
                         "inconclusive")

    def test_cli(self):
        console, rotated, empty, log = [self.root / n for n in ("console", "old", "empty", "latest")]
        console.write_bytes(BOOT)
        rotated.write_bytes(LOG + START + BOUND + BSS + LINK)
        empty.write_bytes(b"")
        log.write_bytes(b"private-sentinel\n" + RESULT)
        script = Path(__file__).with_name("check_wifi_guest.py")
        for files, code in (((empty, rotated, log), 0), ((log, rotated), 2), ((log,), 2)):
            result = subprocess.run([sys.executable, "-B", script, console, self.root, *files], capture_output=True)
            self.assertEqual(result.returncode, code)
            self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)
        for payload, flags, code in ((RESULT, ["--reconfirm"], 2), (RENEWED, [], 2), (RENEWED, ["--reconfirm"], 0)):
            log.write_bytes(payload)
            result = subprocess.run([sys.executable, "-B", script, *flags, console, self.root, rotated, log],
                                    capture_output=True)
            self.assertEqual(result.returncode, code)
            self.assertNotIn(b"W0123456789abcdef", result.stdout + result.stderr)

    @unittest.skipUnless(all(os.getenv("WIFI_HWSIM_" + name) for name in ("CONSOLE", "FOLDER", "PEER", "LOGS")),
                         "needs matched Android station and peer evidence")
    def test_post_boot_peer_without_iwifi(self):
        folder = Path(os.environ["WIFI_HWSIM_FOLDER"])
        console = Path(os.environ["WIFI_HWSIM_CONSOLE"])
        logs = os.environ["WIFI_HWSIM_LOGS"].split(os.pathsep)
        command = [sys.executable, "-B", Path(__file__).with_name("check_wifi_guest.py"),
                   "--after-boot", folder / "mid4x10-vm-check", "--http-peer", os.environ["WIFI_HWSIM_PEER"],
                   "--no-iwifi", "--link-window", console, folder / "mid4x10-vm-join", *logs]
        result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 0)
        for key in (b"no_iwifi_branch", b"after_boot", b"peer_http", b"link_window"):
            self.assertIn(key, result.stdout)
        # Keep the valid association and peer response. A positive service
        # manager lookup alone must invalidate this particular profile.
        mixed = self.root / "contradiction"
        mixed.write_bytes(console.read_bytes() + b"\\nservicemanager: Caller(pid=1) Found "
                          b"android.hardware.wifi.IWifi/default in device VINTF manifest.\\n")
        command[command.index(console)] = mixed
        result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout.splitlines()[-1], b"Missing or failed: no_iwifi_branch")

    @unittest.skipUnless(all(os.getenv("WIFI_WPA2_" + name) for name in ("CONSOLE", "FOLDER", "PEER", "LOGS")),
                         "needs matched Android WPA2 and peer evidence")
    def test_protected_android_http(self):
        folder = Path(os.environ["WIFI_WPA2_FOLDER"])
        traces = os.environ["WIFI_WPA2_LOGS"].split(os.pathsep)
        command = [sys.executable, "-B", Path(__file__).with_name("check_wifi_guest.py"),
                   "--wpa2", "--after-boot", folder / "mid4x10-vm-check",
                   "--http-peer", os.environ["WIFI_WPA2_PEER"], "--no-iwifi",
                   os.environ["WIFI_WPA2_CONSOLE"], folder / "mid4x10-vm-join", *traces]
        media = os.getenv("WIFI_WPA2_MEDIA")
        if media:
            quiet = command.copy()
            command[3:3] = ["--webview-peer", media, "--netd-alerts", "--peer-range",
                            "--peer-memfd", "--isolated-renderer", "--peer-play-first"]
        window = os.getenv("WIFI_WPA2_WINDOW") == "1"
        if window:
            command.insert(3, "--link-window")
        result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 0)
        if window:
            self.assertIn(b"Station polls:", result.stdout)
            self.assertIn(b"link_window", result.stdout)
        if media:
            for check in (b"netd_alerts", b"peer_range", b"webview_peer", b"peer_audio_services"):
                self.assertIn(check, result.stdout)
            # Quiet HTTP evidence must reject a run with a WebView launch.
            result_quiet = subprocess.run(quiet, capture_output=True)
            self.assertEqual(result_quiet.returncode, 2)
            self.assertIn(b"after_boot", result_quiet.stdout.splitlines()[-1])
        self.assertIn(b"wpa2_ccmp", result.stdout)
        self.assertIn(b"peer_http", result.stdout)
        if media:
            command = quiet  # WebView mode requires --wpa2 at argument parsing.
        command.remove("--wpa2")
        result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"midlab_link", result.stdout.splitlines()[-1])

    def test_optional_no_iwifi_branch(self):
        branch = b"WifiNative: Vendor Hal not supported, ignoring createStaIface."
        found = (b"servicemanager: Caller(pid=680,uid=1000,sid=u:r:system_server:s0) Found "
                 b"android.hardware.wifi.IWifi/default in device VINTF manifest.")
        row = STAMP + b"1000 680 721 I " + branch + b"\n"
        start = row.replace(b"createStaIface", b"start")
        valid = GOOD.replace(row, start + row)
        self.assertTrue(no_iwifi_branch(b"", valid))
        for bad in (GOOD, valid.replace(row, b""), valid + found, valid + row, valid + start,
                    valid.replace(start + row, row + start), valid.replace(start, start.replace(b"680", b"681"))):
            self.assertFalse(no_iwifi_branch(b"", bad))
        self.assertFalse(no_iwifi_branch(found, valid))
        self.assertTrue(all(assess(BOOT, GOOD + found, self.root).values()))
        console, rotated, latest = [self.root / n for n in ("no-iwifi-console", "no-iwifi-old", "no-iwifi-latest")]
        console.write_bytes(BOOT)
        rotated.write_bytes(LOG.replace(row, start + row) + START + BOUND + BSS + LINK)
        latest.write_bytes(RESULT + found)
        script = Path(__file__).with_name("check_wifi_guest.py")
        normal = subprocess.run([sys.executable, "-B", script, console, self.root, rotated, latest],
                                capture_output=True)
        strict = subprocess.run([sys.executable, "-B", script, "--no-iwifi", console, self.root, rotated, latest],
                                capture_output=True)
        self.assertEqual(normal.returncode, 0)
        self.assertEqual(strict.returncode, 2)
        self.assertIn(b"no_iwifi_branch", strict.stdout)
        latest.write_bytes(RESULT)
        success = subprocess.run(strict.args, capture_output=True)
        self.assertEqual(success.returncode, 0)
