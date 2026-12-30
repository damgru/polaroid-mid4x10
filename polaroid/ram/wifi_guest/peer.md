# HTTP between isolated ARM guests

This diskless smoke test gives each side its own Linux TCP/IP stack. The first
guest hosts the hwsim AP on wlan1 and a station on wlan0. The second
station has a distinct permanent MAC and an IPv6 link-local HTTP server.
The stations request random pre-association addresses. The medium tracks
each automatic radio by its stable hwsim transmitter ID (42 prefix) and
learns the scan and association addresses from the driver. The peer uses
its explicitly supplied MAC. A missing sender fails the test.

Two QEMU processes share a private vhost-user medium with AOSP wmediumd.
Each has one Cortex-A7 vCPU, 256 MiB of separate memfd-backed RAM and no
host NIC. The trusted local backend can access both guests' RAM. Use only
empty disposable guests without host devices, user data or external links.

Use Linux, Python 3, a host C compiler, libnl-3.so.200 and libnl-genl-3.so.200.
Put clang, ld.lld and qemu-system-arm on PATH. The tested QEMU 10.2 device
is vhost-user-test-device with virtio-id 29 and two queues. Use Android 17
sources, an ARM product with bootstrap Bionic, and a matching ARM kernel
build with a source symlink, virtio-mmio and the three hwsim test modules
from the Wi-Fi smoke test. Run as an unprivileged user from the project root.
Use absolute paths without spaces and a private TMPDIR outside the sources.

```sh
umask 077
PRODUCT="$OUT_DIR/target/product/mid4x10"
W=$(mktemp -d)
D="$PWD/polaroid/ram"
mkdir "$W/wpa"
(cd "$W/wpa" && bash "$D/wifi/build.sh" "$AOSP" "$OUT_DIR" "$PRODUCT") &&
python3 -B "$D/wifi_guest/peer.py" "$AOSP" "$PRODUCT" "$KERNEL_OUT" \
    "$W/wpa/src/wpa_supplicant/wpa_supplicant" "$W/run"
```

The runner adapts the private backend build to handle QEMU's optional
SET_VRING_ERR eventfd. It starts no host radio or IP listener. The ARM
client links the VM guard and runs as UID/GID 2000. It verifies the complete
fixed HTTP/1.0 response and EOF for `GET /mid4x10`. A successful run requires
both associations and matching evidence from both guests. Inspect the
private dut.log, peer.log and medium.log under the run directory if needed.

This exercises the transport with minimal Linux guests. A full Android
run must independently verify its DHCP lease, echo, SELinux behavior and
the client marker. The link-local exchange cannot establish Internet access.

## WPA2-Personal

The default run still uses an open network. To exercise WPA2, use the
same build and a new work directory. The kernel build must also provide
crypto/ccm.ko and its built-in dependencies.

~~~sh
python3 -B "$D/wifi_guest/peer.py" "$AOSP" "$PRODUCT" "$KERNEL_OUT" \
    "$W/wpa/src/wpa_supplicant/wpa_supplicant" "$W/rsn" --wpa2
~~~

Each run generates one random 256-bit PSK shared by the AP and both
stations. Keep the two initramfs files private. The configurations allow
only RSN with PSK and CCMP for pairwise and group traffic. Both station
logs must show one ordered four-way handshake, the expected AP and
negotiated CCMP before the HTTP result. A disconnect before the transfer
fails the check. The AP shuts down after the client exits, so the server
may report beacon loss after replying.

Two Cortex-A7 runs passed with the standalone AOSP supplicant and Linux
7.3.9. An open control passed HTTP and both of its station logs failed
the WPA2 check as expected. This covers neither the Android framework
credential path nor the tablet's SDIO radio.
