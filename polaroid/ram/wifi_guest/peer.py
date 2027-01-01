#!/usr/bin/env python3
"""Build a one-shot HTTP test with two diskless ARM guests on a private Unix socket."""
import argparse
import hashlib
import os
from pathlib import Path
import secrets
import subprocess as sp
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build import build

# Auto-created radios use addresses[1] (bit 0x40 set) for hwsim TX and
# ADD_MAC_ADDR. An explicitly assigned peer uses its supplied MAC for both.
CONFIG = """ifaces : {
    count = 3;
    ids = ["42:00:00:00:00:00", "42:00:00:00:01:00", "02:15:b2:00:00:00"];
};
"""

# Keep the host endpoint fixed to vhost-user. No netlink, RPC or management interface.
MAIN = """
#include <sys/eventfd.h>
int wmediumd_main(int, char **, int, int);
int main(void) {
    char *args[] = {"wmediumd", "-c", "peer.cfg", "-u", "medium.sock", NULL};
    int fd = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
    if (fd < 0) return 1;
    return wmediumd_main(5, args, fd, -1);
}
"""


def host(aosp):
    d = aosp / "external/wmediumd/wmediumd"
    lib = aosp / "external/libconfig/lib"
    # QEMU sends SET_VRING_ERR (14). Register and release the optional eventfd
    # like the call descriptor, in the private build only.
    vhost = (d / "lib/vhost.c").read_text()
    if "VHOST_USER_SET_VRING_ERR" in (d / "inc/usfstl/vhostproto.h").read_text():
        raise ValueError("Check upstream vhost-user support before adapting this version")
    start = vhost.index("case VHOST_USER_SET_VRING_CALL:")
    case = vhost[start:vhost.index("case VHOST_USER_GET_PROTOCOL_FEATURES:", start)]
    registration = case.replace("VHOST_USER_SET_VRING_CALL", "14").replace("call_fd", "err_fd")
    vhost = vhost[:start] + registration + vhost[start:]
    for anchor in ("int call_fd;", "dev->virtqs[i].call_fd = -1;"):
        if vhost.count(anchor) != 1:
            raise ValueError("Unexpected vhost queue layout")
        vhost = vhost.replace(anchor, anchor + "\n" + anchor.replace("call_fd", "err_fd"))
    cleanup = "usfstl_vhost_user_update_virtq_kick(dev, virtq, -1);"
    vhost = vhost.replace(cleanup, cleanup + """
        if (dev->virtqs[virtq].err_fd >= 0) close(dev->virtqs[virtq].err_fd);""", 1)
    vhost = vhost.replace("virtq <= dev->ext.server->max_queues", "virtq < dev->ext.server->max_queues")
    Path("backend.c").write_text(vhost + MAIN)
    Path("peer.cfg").write_text(CONFIG)
    sp.run(["cc", "-std=gnu11", "-O1", "-Wno-format-zero-length", "-Wno-unused-result",
            "-DHAVE_USELOCALE", "-DHAVE_FREELOCALE", "-DHAVE_NEWLOCALE",
            '-DVERSION_STR="0.3.1"', "-DCONFIG_LIBNL30", "-I", d / "inc", "-I", lib,
            "-I", aosp / "external/libnl/include", "backend.c", *d.glob("*.c"),
            *(p for p in (d / "lib").glob("*.c") if p.name != "vhost.c"), *lib.glob("*.c"),
            "-lpthread", "-lm", "-l:libnl-3.so.200", "-l:libnl-genl-3.so.200", "-o", "wmediumd"],
           check=True)


def protected_config(content, psk):
    marker = b" key_mgmt=NONE\n"
    if content.count(marker) != 1 or len(psk) != 32:
        raise ValueError("Expected the open lab template and one 256-bit PSK")
    return content.replace(marker, b" key_mgmt=WPA-PSK\n proto=RSN\n pairwise=CCMP\n"
                           b" group=CCMP\n psk=" + psk.hex().encode() + b"\n")


def launch_after_http(script, *, cache_limit=False):
    # Only alter the private disposable script. Keep HTTP evidence independent.
    hook = b"                    (http6) >http6.events\n"
    if script.count(hook) != 1:
        raise ValueError("Missing or repeated post-DHCP HTTP check")
    launch = (HERE / "media-launch.sh").read_bytes()
    before = b"    limit=12\n"
    if script.count(before) != 1:
        raise ValueError("Missing or repeated after-boot guard")
    cache = (HERE / "media-cache.sh").read_bytes() if cache_limit else b""
    return script.replace(before, media_home() + cache + before).replace(hook, launch)


def media_home():
    # Keep the wake-up and permission checks outside the radio transfer.
    from secure_guest import DISMISS_NONE, focus_probe
    return (b'    [ "$2" = --http-peer ] && isolated && [ "$(getenforce)" = Enforcing ] || exit 19\n'
            b'    (' + DISMISS_NONE % 45 + focus_probe(8, immediate=True) + b') >/dev/null 2>&1 || {\n'
            b'        log -p e -t MidVmMedia home-unconfirmed\n'
            b'        exit 20\n'
            b'    }\n'
            b'    log -p i -t MidVmMedia home-focused || exit 21\n')


def android_pair(*, media=False, cache_limit=False):
    """Generate only the two private replacements for the guarded after-boot fixture."""
    if cache_limit and not media:
        raise ValueError("Cache limit requires the disposable WebView test")
    password = secrets.token_hex(16).encode("ascii")
    psk = hashlib.pbkdf2_hmac("sha1", password, b"midlab", 4096, 32)
    ap = (HERE.parent / "wifi/ap.conf").read_bytes()
    script = (HERE / "mid4x10-vm-join.sh").read_bytes()
    request = b"cmd wifi connect-network midlab open -r none"
    if (script.count(request) != 1 or ap.count(b' ssid="midlab"\n') != 1
            or ap.count(b" mode=2\n") != 1 or b"beacon_int=" in ap):
        raise ValueError("Unexpected Android hwsim template")
    ap = ap.replace(b" mode=2\n", b" mode=2\n beacon_int=300\n")
    join = script.replace(request, b"cmd wifi connect-network midlab wpa2 " + password + b" -r none")
    return psk, protected_config(ap, psk), launch_after_http(join, cache_limit=cache_limit) if media else join


def webm_ranges(data):
    """Two separate TCP connections, with the tail requested first."""
    total = len(data)
    if not 8192 <= total <= 65536 or not data.startswith(b"\x1aE\xdf\xa3"):
        raise ValueError("Unexpected WebM fixture")
    for start, end in ((4096, total - 1), (0, 4095)):
        request = (f"GET /fixture.webm HTTP/1.1\r\nHost: midlab\r\nRange: bytes={start}-{end}\r\n"
                   "Connection: close\r\n\r\n")
        header = ("HTTP/1.1 206 Partial Content\r\nContent-Type: video/webm\r\n"
                  f"Content-Range: bytes {start}-{end}/{total}\r\nContent-Length: {end-start+1}\r\n"
                  "Connection: close\r\n\r\n")
        yield request, header.encode() + data[start:end+1]


def webm_header(*, media=False):
    sys.path.insert(0, str(HERE.parents[1]))
    from android.build_webview_probe import video_fixture
    data = video_fixture(srgb=True, opus=True)["fixture.webm"]
    if media:
        with Path("peer_clip.h").open("x") as header:
            print("static const unsigned char clip[] = {", file=header)
            for pos in range(0, len(data), 32):
                print(",".join(map(str, data[pos:pos+32])) + ",", file=header)
            print("};", file=header)
        return len(data)
    entries = []
    with Path("peer_webm.h").open("x") as header:
        for i, (request, response) in enumerate(webm_ranges(data)):
            print(f"static const unsigned char part{i}[] = {{", file=header)
            for pos in range(0, len(response), 32):
                print(",".join(map(str, response[pos:pos+32])) + ",", file=header)
            print("};", file=header)
            escaped = request.replace("\r\n", "\\r\\n")
            entries.append(f'    {{"{escaped}", part{i}, sizeof(part{i})}},')
        print("static const struct exchange exchanges[] = {", *entries, "};", sep="\n", file=header)
    return len(data)


def guests(aosp, system, kernel, wpa, *, wpa2=False, android=False, webm=False, media=False, cache_limit=False):
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    libc = aosp / "bionic/libc"
    crt = libc / "arch-common/bionic"
    lib = system / "lib"
    headers = ("include", "kernel/uapi", "kernel/uapi/asm-arm", "kernel/android/uapi")
    files = [(name, 0o40755, b"") for name in
             ("system", "system/bin", "system/lib", "linkerconfig", "vendor", "vendor/etc", "vendor/etc/wifi")]
    files += [("linkerconfig/ld.config.txt", 0o100644,
               b"dir.probe = /system/bin\n[probe]\nnamespace.default.isolated = true\n"
               b"namespace.default.search.paths = /system/lib\n"),
              ("midlab-only", 0o100400, b"1"),
              ("vendor/etc/wifi/mid4x10-vm-hwsim", 0o100644, b"mid4x10-disposable-hwsim-v1\n"),
              ("system/bin/linker", 0o100755, (system / "bin/bootstrap/linker").read_bytes()),
              ("system/bin/wpa", 0o100755, wpa.read_bytes())]
    for name in ("libc", "libm", "libdl", "libnl", "libc++"):
        folder = lib / "bootstrap" if name in ("libc", "libm", "libdl") else lib
        files.append((f"system/lib/{name}.so", 0o100644, (folder / f"{name}.so").read_bytes()))
    if android and not wpa2:
        raise ValueError("The Android pair requires WPA2")
    if wpa2:
        if android:
            psk, ap, join = android_pair(media=media, cache_limit=cache_limit)
        else:
            psk = os.urandom(32)
        files.append(("ccm.ko", 0o100400, (kernel / "crypto/ccm.ko").read_bytes()))
    for path in (kernel / "lib/crypto/libarc4.ko", kernel / "net/mac80211/mac80211.ko",
                 kernel / "drivers/net/wireless/virtual/mac80211_hwsim.ko",
                 HERE.parent / "wifi/ap.conf", HERE.parent / "wifi/sta.conf"):
        content = path.read_bytes()
        if wpa2 and path.suffix == ".conf":
            content = ap if android and path.name == "ap.conf" else protected_config(content, psk)
        if path.name == "sta.conf":
            # Keep scan randomization separate from the association address.
            content = b"preassoc_mac_addr=1\n" + content
        files.append((path.name, 0o100400, content))
    for dest, sources in (("probe", ["peer_server.c"]), ("mid4x10-vm-http6", ["peer_client.c", "guard.c"])):
        if media and dest == "probe":
            sources.append("peer_media.c")
        sp.run([clang / "bin/clang", "--target=armv7a-linux-androideabi37",
                *(["-DMID_MEDIA", "-I", "."] if media and dest == "probe" else []), "-mcpu=cortex-a7",
                *(["-DMID_WEBM", "-I", "."] if webm else []),
                "-marm", "-fPIE", "-Os", "-D_GNU_SOURCE", "-nostdlibinc", "-I", libc,
                *[arg for h in headers for arg in ("-isystem", libc / h)],
                "-I", aosp / "external/libnl/include", "-I", kernel / "source/drivers/net/wireless/virtual",
                "-nostdlib", "-pie", "-fuse-ld=lld", "-Wl,-z,now,-z,relro", crt / "crtbegin.c",
                *[HERE / name for name in sources], *([lib / "libnl.so"] if dest == "probe" else []),
                lib / "bootstrap/libc.so", clang / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a",
                crt / "crtend.S", "-o", dest], check=True)
        files.append(("system/bin/" + dest, 0o100755, Path(dest).read_bytes()))
    for role, extra in (("dut", []), ("peer", [("peer", 0o100400, b"1")])):
        Path(role + ".gz").write_bytes(build(thumb=True, first_stage=True, extra=files + extra))
    if android:
        return ap, join


def check_wpa2(lines, transfer):
    ap = b"02:00:00:00:01:00"
    events = [
        b"wlan0: Associated with " + ap,
        b"wlan0: WPA: RX message 1 of 4-Way Handshake from " + ap + b" (ver=2)",
        b"wlan0: WPA: Sending EAPOL-Key 2/4",
        b"wlan0: RSN: RX message 3 of 4-Way Handshake from " + ap + b" (ver=2)",
        b"wlan0: WPA: Sending EAPOL-Key 4/4",
        b"wlan0: WPA: Key negotiation completed with " + ap + b" [PTK=CCMP GTK=CCMP]",
        b"wlan0: CTRL-EVENT-CONNECTED - Connection to " + ap + b" completed [id=0 id_str=]",
        transfer,
    ]
    # Under load the AP can repeat message 1 before it receives message 2.
    # Only complete 1/2 pairs may repeat, in the same association before 3.
    observed = [line for line in lines if line == transfer or line.startswith((
        b"wlan0: Associated with ", b"wlan0: WPA: RX message ", b"wlan0: RSN: RX message ",
        b"wlan0: WPA: Sending EAPOL-Key ", b"wlan0: WPA: Key negotiation completed with ",
        b"wlan0: CTRL-EVENT-CONNECTED "))]
    pairs = observed.count(events[1])
    if not pairs or observed != events[:1] + events[1:3] * pairs + events[3:]:
        raise ValueError("Expected one ordered RSN handshake and CCMP transfer")
    if any(line.startswith(b"wlan0: CTRL-EVENT-DISCONNECTED") for line in lines[:lines.index(transfer)]):
        raise ValueError("Station disconnected before HTTP completed")


def smoke(kernel, *, wpa2=False, webm=False, media=False):
    jobs = []

    def start(name, cmd):
        with Path(name + ".log").open("xb") as log:
            proc = sp.Popen(cmd, stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT)
        jobs.append(proc)
        return proc

    try:
        medium = start("medium", ["./wmediumd"])
        for _ in range(100):
            if Path("medium.sock").is_socket():
                break
            time.sleep(.05)
        else:
            raise ValueError("Private radio backend did not start")
        for role in ("dut", "peer"):
            start(role, ["qemu-system-arm", "-nodefaults", "-nic", "none", "-nographic", "-no-reboot",
                         "-serial", "stdio", "-accel", "tcg", "-machine", "virt,highmem=off,memory-backend=mem",
                         "-object", "memory-backend-memfd,id=mem,share=on,size=256M",
                         "-m", "256", "-cpu", "cortex-a7", "-smp", "1",
                         "-global", "virtio-mmio.force-legacy=false",
                         "-chardev", "socket,id=medium,path=medium.sock",
                         "-device", "vhost-user-test-device,chardev=medium,virtio-id=29,num_vqs=2,vq_size=64",
                         "-kernel", kernel / "arch/arm/boot/zImage", "-initrd", role + ".gz",
                         "-append", "console=ttyAMA0 panic=1 loglevel=4"])
        for job in jobs[1:]:
            if job.wait(timeout=150) or medium.poll() is not None:
                raise ValueError("Guest or medium failed")
        if b"Unable to find sender station" in Path("medium.log").read_bytes():
            raise ValueError("The medium lost a sender during the association test")
        for role, expected in (("dut", ["wlan1: AP-STA-CONNECTED 02:15:b2:00:00:00",
                                        "wlan1: AP-STA-CONNECTED 02:00:00:00:00:00",
                                        "peer-forward-present", "peer-http-verified"]),
                               ("peer", ["Radio ACK 0", "PEER134 listening", "PEER134 exact request and reply"])):
            lines = Path(role + ".log").read_bytes().splitlines()
            if media:
                if role == "peer":
                    expected.extend(["PEER134 media listening", "PEER134 media complete"])
                else:
                    expected.append("PEER134 media received")
            if webm and role == "dut":
                expected.insert(-1, "peer-webm-ranges-verified")
            if wpa2:
                check_wpa2(lines, expected[-1].encode())
            if b"PEER134 FAIL" in lines or b"Kernel panic" in b"\n".join(lines):
                raise ValueError(f"{role} failed")
            for text in expected + ["PEER134 PASS 0", "MIDB147PCE51: Android child exited cleanly"]:
                if lines.count(text.encode()) != 1:
                    raise ValueError(f"Missing or ambiguous {role} evidence: {text}")
    finally:
        for proc in reversed(jobs):
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=3)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
        if Path("medium.sock").is_socket():
            Path("medium.sock").unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = ("aosp", "product", "kernel", "wpa", "work")
    for name in inputs:
        parser.add_argument(name, type=Path)
    parser.add_argument("--wpa2", action="store_true", help="require RSN with CCMP on both stations")
    parser.add_argument("--android-pair", action="store_true",
                        help="also stage matching private AP and Android join files after a successful WPA2 run")
    parser.add_argument("--webm", action="store_true", help="verify two WPA2 HTTP ranges of synthetic VP9/Opus")
    parser.add_argument("--webview-peer", action="store_true",
                        help="stage the Android WebView launch and serve WebM from the peer")
    parser.add_argument("--cache-limit", action="store_true",
                        help="test eight cached processes before the disposable guest connects")
    args = parser.parse_args()
    if args.cache_limit and not args.webview_peer:
        parser.error("--cache-limit requires --webview-peer")
    if args.webview_peer and not args.android_pair:
        parser.error("--webview-peer requires --android-pair")
    if args.webm and (not args.wpa2 or args.android_pair):
        parser.error("--webm requires --wpa2 and a diskless pair")
    if args.android_pair and not args.wpa2:
        parser.error("--android-pair requires --wpa2")
    aosp, product, kernel, wpa, work = (getattr(args, name).resolve() for name in inputs)
    if os.geteuid() == 0 or any(work.is_relative_to(r) for r in (HERE.parents[2], aosp, product, kernel)):
        parser.error("Use an unprivileged user and a new private work directory outside all inputs")
    os.umask(0o077)
    work.mkdir(mode=0o700)
    os.chdir(work)
    os.environ["TMPDIR"] = str(work)
    host(aosp)
    if args.webm or args.webview_peer:
        size = webm_header(media=args.webview_peer)
    pair = guests(aosp, product / "system", kernel, wpa, wpa2=args.wpa2,
                  android=args.android_pair, webm=args.webm, media=args.webview_peer,
                  cache_limit=args.cache_limit)
    smoke(kernel, wpa2=args.wpa2, webm=args.webm, media=args.webview_peer)
    if args.webm:
        print(f"Verified both WebM ranges ({size} bytes).")
    if pair:
        stage = work / "android"
        stage.mkdir(mode=0o700)
        for name, data in zip(("mid4x10-vm-ap.conf", "mid4x10-vm-join.sh"), pair):
            (stage / name).write_bytes(data)
    if args.wpa2:
        print("Both stations completed WPA2-PSK with CCMP before HTTP.")
    print("Both isolated ARM guests verified HTTP over hwsim.")


if __name__ == "__main__":
    main()
