"""Regression tests for the two-station ARM hwsim fixture."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from check_wifi_guest import media_peer
from ram.wifi_guest.peer import HERE, android_pair, check_wpa2, launch_after_http, media_home, protected_config, webm_ranges


class PeerTest(unittest.TestCase):
    def test_webm_ranges(self):
        blob = b"\x1aE\xdf\xa3" + bytes(range(256)) * 40
        tail, head = webm_ranges(blob)
        for (request, response), start, end in ((tail, 4096, 10243), (head, 0, 4095)):
            self.assertIn(f"\r\nRange: bytes={start}-{end}\r\n", request)
            headers, body = response.split(b"\r\n\r\n", 1)
            self.assertTrue(headers.startswith(b"HTTP/1.1 206 Partial Content\r\n"))
            self.assertIn(b"Content-Type: video/webm", headers)
            self.assertIn(f"Content-Range: bytes {start}-{end}/10244".encode(), headers)
            self.assertIn(f"Content-Length: {len(body)}\r\n".encode(), headers)
            self.assertEqual(body, blob[start:end+1])
        for bad in (blob[:4096], blob * 7, blob[1:]):
            with self.assertRaises(ValueError):
                list(webm_ranges(bad))

    def test_android_credentials_and_guards(self):
        psk, ap, join = android_pair()
        self.assertNotEqual(psk, android_pair()[0])
        self.assertEqual(ap.count(b" beacon_int=300\n"), 1)
        self.assertEqual(ap.count(b" psk=" + psk.hex().encode() + b"\n"), 1)
        passwords = re.findall(rb"cmd wifi connect-network midlab wpa2 ([a-f0-9]{32}) -r none", join)
        self.assertEqual(len(passwords), 1)
        self.assertEqual(hashlib.pbkdf2_hmac("sha1", passwords[0], b"midlab", 4096, 32), psk)
        original = (HERE / "mid4x10-vm-join.sh").read_bytes()
        self.assertEqual(join.replace(b"wpa2 " + passwords[0], b"open"), original)

    def test_media_launch_requires_verified_peer(self):
        _, _, script = android_pair(media=True)
        self.assertIn(b"if wait_for_peer && isolated", script)
        self.assertEqual(script.count(media_home()), 1)
        self.assertLess(script.index(b"gate.ready"), script.index(media_home()))
        self.assertLess(script.index(media_home()), script.index(b"cmd wifi connect-network"))
        self.assertNotIn(media_home(), android_pair()[2])
        self.assertLess(script.index(b"while ! (http6)"), script.index(b"cmd package grant"))
        self.assertLess(script.index(b"cmd package grant"), script.index(b"cmd activity start"))
        self.assertEqual(script.count(b"org.mid4x10.webprobe.VIDEO"), 1)
        with self.assertRaises(ValueError):
            launch_after_http(script)

    def test_media_home_only_on_unprotected_guest(self):
        harness = r"""
isolated() { [ "$MODE" != device ]; }
getenforce() { if [ "$MODE" = permissive ]; then echo Permissive; else echo Enforcing; fi; }
sleep() { :; }
log() { echo "$5"; }
cmd() { [ "$*" = "window dismiss-keyguard" ] && echo requested >>actions; }
dumpsys() {
    if [ "$3" = lock_settings ]; then
        printf '  User 0\n    CredentialType: %s\n' "$KIND"
        [ "$MODE" != extra ] || echo '  User 10'
        [ "$MODE" != timeout ]
    elif [ "$MODE" != locked ]; then
        echo '  mCurrentFocus=Window{abc u0 com.android.launcher3/.Launcher}'
    fi
}
"""
        with tempfile.TemporaryDirectory() as work:
            for mode, kind, requested, status in (
                    ("ok", "NONE", True, 0), ("device", "NONE", False, 19),
                    ("permissive", "NONE", False, 19),
                    ("extra", "NONE", False, 20), ("timeout", "NONE", False, 20),
                    ("ok", "PIN", False, 20), ("locked", "NONE", True, 20)):
                with self.subTest(mode=mode, kind=kind):
                    path = Path(work) / "actions"
                    path.write_text("")
                    result = subprocess.run(["sh", "-c", harness + media_home().decode(),
                                             "join", "--after-boot", "--http-peer"],
                                            env=dict(os.environ, KIND=kind, MODE=mode), cwd=work,
                                            capture_output=True, timeout=5)
                    self.assertEqual(result.returncode, status)
                    self.assertEqual(b"home-focused" in result.stdout, status == 0)
                    self.assertEqual(path.read_text().splitlines(), ["requested"] if requested else [])

    def test_refused_connection_only(self):
        harness = r"""
http6() {
    echo attempt >>calls
    echo peer-forward-present
    if [ "$(wc -l <calls)" -le "$FAILURES" ]; then
        echo "peer-error-tcp-connect-errno-$ERROR"
        echo client-exit-13
        return 1
    fi
    echo peer-http-verified
}
isolated() { return 0; }
getenforce() { echo Enforcing; }
sleep() { :; }
log() { :; }
timeout() { echo "$3" >>actions; }
"""
        with tempfile.TemporaryDirectory() as work:
            for failures, error, attempts, launched in (
                    (0, 111, 1, True), (1, 111, 2, True), (3, 111, 4, True),
                    (4, 111, 4, False), (1, 110, 1, False), (1, 13, 1, False)):
                with self.subTest(failures=failures, error=error):
                    calls = Path(work) / "calls"
                    actions = Path(work) / "actions"
                    calls.write_text("")
                    actions.write_text("")
                    subprocess.run(["sh", "-c", harness + (HERE / "media-launch.sh").read_text()],
                                   cwd=work, check=True, timeout=5,
                                   env=dict(os.environ, FAILURES=str(failures), ERROR=str(error)))
                    self.assertEqual(len(calls.read_text().splitlines()), attempts)
                    self.assertEqual(actions.read_text().splitlines(), ["package", "activity"] if launched else [])

    def test_only_rsn_ccmp(self):
        key = os.urandom(32)
        for name in ("ap.conf", "sta.conf"):
            template = (HERE.parent / "wifi" / name).read_bytes()
            config = protected_config(template, key)
            self.assertNotIn(b"key_mgmt=NONE", config)
            for line in (b" key_mgmt=WPA-PSK", b" proto=RSN", b" pairwise=CCMP",
                         b" group=CCMP", b" psk=" + key.hex().encode()):
                self.assertEqual(config.splitlines().count(line), 1)
            for bad in (config, template + template):
                with self.assertRaises(ValueError):
                    protected_config(bad, key)
            with self.assertRaises(ValueError):
                protected_config(template, key[:-1])

    def test_no_open_or_interrupted_transfer(self):
        lines = b"""wlan0: Associated with 02:00:00:00:01:00
wlan0: WPA: RX message 1 of 4-Way Handshake from 02:00:00:00:01:00 (ver=2)
wlan0: WPA: Sending EAPOL-Key 2/4
wlan0: RSN: RX message 3 of 4-Way Handshake from 02:00:00:00:01:00 (ver=2)
wlan0: WPA: Sending EAPOL-Key 4/4
wlan0: WPA: Key negotiation completed with 02:00:00:00:01:00 [PTK=CCMP GTK=CCMP]
wlan0: CTRL-EVENT-CONNECTED - Connection to 02:00:00:00:01:00 completed [id=0 id_str=]
peer-http-verified""".splitlines()
        markers = [b"PEER134 listening", b"PEER134 exact request and reply",
                   b"PEER134 media listening", b"PEER134 media complete", b"PEER134 PASS 0"]
        def valid(rows):
            return media_peer(b"\r\n".join(lines[:-1] + rows))
        self.assertTrue(valid(markers))
        for i in range(len(markers)):
            self.assertFalse(valid(markers[:i] + markers[i+1:]))
            self.assertFalse(valid(markers[:i] + markers[i:]*2))
        self.assertFalse(valid(markers[:3] + [b"wlan0: CTRL-EVENT-DISCONNECTED"] + markers[3:]))
        self.assertFalse(valid(markers[::-1]))
        self.assertFalse(valid(markers + [b"Kernel panic"]))
        end = lines[-1]
        check_wpa2(lines, end)
        check_wpa2(lines[:3] + lines[1:], end)
        for retry in (lines[1:2], lines[2:3], lines[2:0:-1], lines[3:5],
                      [lines[1].replace(b"01:00", b"02:00"), lines[2]]):
            with self.assertRaises(ValueError):
                check_wpa2(lines[:3] + retry + lines[3:], end)
        for i in range(len(lines)):
            with self.assertRaises(ValueError):
                check_wpa2(lines[:i] + lines[i+1:], end)
        for invalid in (lines + lines, lines[:1] + lines[-2:], lines[::-1],
                        lines[:-1] + [b"wlan0: CTRL-EVENT-DISCONNECTED", end],
                        [line.replace(b"GTK=CCMP", b"GTK=TKIP") for line in lines]):
            with self.assertRaises(ValueError):
                check_wpa2(invalid, end)
