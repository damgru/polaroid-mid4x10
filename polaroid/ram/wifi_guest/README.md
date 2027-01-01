# Disposable Android hwsim DHCP test

Use only a private copy of the mid4x10 ARM QEMU system with a fresh data
partition. The test guest must use the virt machine with no host networking,
device passthrough, physical radios or external wireless medium. Load
mac80211_hwsim with radios=2 using image_boot.py --wifi-hwsim.
Do not install these files on hardware or include them in the product.

From the repository root, use the existing Android 17 ARM product and the
native tools described for ram/wifi. The builder does not start QEMU or edit
images. AOSP, OUT_DIR and TMPDIR must have paths without spaces for the
standalone supplicant Makefile.

```sh
python3 -B polaroid/android/build_wifi_guest.py --host-only
python3 -B -m unittest discover -s polaroid -p test_wifi_fixture.py
python3 -B polaroid/android/build_wifi_guest.py --isolated-hwsim \
    "$AOSP" "$OUT_DIR/target/product/mid4x10" "$NEW_PRIVATE_DIRECTORY"
```

The staged system subtree mirrors the VM filesystem. Copy it only into a
disposable offline image. Use root ownership, mode 0755 for directories and
ELFs and 0644 for the remaining files, including the script run by sh.
Retain existing directory contexts and set the following file contexts.

| Staged files | SELinux label |
| --- | --- |
| system/vendor/bin/hw/mid4x10-vm-ap and mid4x10-vm-lease | u:object_r:hal_wifi_supplicant_default_exec:s0 |
| system/vendor/etc/init/*.rc and system/vendor/etc/wifi/* | u:object_r:vendor_configs_file:s0 |
| system/etc/init/mid4x10-vm-join.rc and system/etc/mid4x10-vm-join.sh | u:object_r:system_file:s0 |

The VM station configuration replaces the copy of wpa_supplicant.conf to
limit scans to 2412 MHz. Keep the existing Android AIDL supplicant for wlan0.
Both standalone programs require the explicit mid4x10-vm-hwsim marker,
linux,dummy-virt device tree model and exactly two synthetic radios with the
expected wlan0 and wlan1 sysfs paths. Startup fails closed with exit codes
70, 71 and 72 respectively. Do not relax SELinux if a guard cannot run.

The VM shell harness enables Wi-Fi with cmd wifi set-wifi-enabled enabled
after sys.boot_completed. Init starts the test AP on wlan1 when Android's
supplicant starts. The responder tolerates the initial interface-down error.
The shell requests midlab once. The framework may reassociate automatically.
The single-client fixture answers DHCP discovery, initial address selection
and broadcast INIT-REBOOT requests for the same lease. It also responds
to ARP for the test gateway. It has no
DNS server, routing or uplink.

Check the private VM console and matching logcat rotations after collecting
the shell directory from /data/local/tmp/mid4x10-vm-join. Order the files
oldest first. Preserve whole observations privately.

```sh
python3 -B polaroid/check_wifi_guest.py "$CONSOLE" "$JOIN" "$OLDEST_LOG" "$LATEST_LOG"
```

For a reassociation using a cached lease, pass `--reconfirm` to require
a valid NetworkStack cache entry, a broadcast request without a server
identifier, a matching ACK packet and lease confirmation on the latest
association. Run the default check separately on a fresh acquisition to
verify DISCOVER, OFFER, REQUEST and ACK.

## Optional IpClient snapshot

For an isolated guest, append `--ipclient` to the service command in the
private staged copy of `system/etc/init/mid4x10-vm-join.rc` before boot.

```text
service mid4x10-vm-join /system/bin/sh /system/etc/mid4x10-vm-join.sh --ipclient
```

After a connection request, the script collects one bounded
`dumpsys network_stack` snapshot on exit. Allow up to 60 additional seconds
for the service to exit. Only selected wlan0 event names or `unavailable`
are saved in `ipclient.events`. The dump and its identifiers stay off disk.
The default command skips the snapshot.

```sh
python3 -B polaroid/check_wifi_guest.py --ipclient "$CONSOLE" "$JOIN" "$OLDEST_LOG" "$LATEST_LOG"
```

The optional line describes the observation. It never changes the exit code.

* `dhcp-confirmed` means the regular DHCP checks passed, independently of
  the optional echo check. This works with older guests.
* `timeout-before-pre-dhcp` requires a completed join service, association
  reported by the shell, NetworkStack and AP evidence, no assigned address
  marker, and a single start followed by the provisioning timeout before
  the first recorded pre-DHCP action. The order describes the retained
  events only. It cannot establish the cause or exclude lost packets.
* `inconclusive` covers missing evidence, mixed attempts and other orders.

For slow QEMU guests, first repeat with one VM on otherwise idle cores and
without concurrent builds or other diagnostics. Keep the same DHCP checks
and Android provisioning deadline. Record fresh observations for each boot.

## Local IPv4 echo

Rebuild and stage the lease responder and join script together for this test.
After Android reports the test address, the shell runs one numeric ping bound
to wlan0. The AP accepts a unicast Echo Request from the synthetic station
only after sending a DHCP ACK. The ARM ping payload consists of an eight-byte
timestamp and the four bytes MID4. The AP never forwards traffic.

Pass `--echo` to the checker, optionally together with `--reconfirm`.
Keep the main log buffer with UID fields and the entire join directory.
This mode requires the shell's start and reply events after address assignment
and ConnectedState, plus a matching echo4 marker. If ping fails or either
guest component is old, the DHCP check can still pass independently.
A later reassociation needs a fresh test to prove the new link.

A successful run proves local association and DHCP assignment for the
observation. It does not establish external connectivity or tablet support.

The first full Android echo pass needed two station associations. On the
second link the framework completed DHCP discovery, offer, request and ACK.
The checker observed ConnectedState, both shell events and the echo4 marker.
The join service exited with status 0 after 236 seconds. This is the service
duration including retries and setup, not the ping round trip. Android also
enabled the virtual Bluetooth adapter during this boot.

In a separate experiment the same diagnostic ran after a join delayed
by 180 seconds. The shell saw association, but IpClient recorded one
start, then EVENT_PROVISIONING_TIMEOUT before both CMD_PRE_DHCP_ACTION
entries. There was no address marker. The host retained exit status 2
for this run and 0 for the earlier confirmed DHCP and echo run.

### Enable Wi-Fi after the boot broadcast

Use a fresh disposable QEMU image with both hwsim radios and no host
network. Replace the usual check service and script with after-boot.rc
as /system/etc/init/mid4x10-vm-check.rc and after-boot.sh as
/system/etc/mid4x10-vm-check.sh. Place the single line
`mid4x10-vm125` with a final newline in /system/etc/mid4x10-disposable-vm.
Retain the vendor hwsim marker. Disable the other enable trigger and
audio and page tests. Append `--after-boot` to the join service command
in mid4x10-vm-join.rc. This enables the event snapshot and allows
12 delayed status polls. The default join still uses six. The gate follows
the system log for the exact user 0 broadcast. If the reader drops, it
falls back to periodic snapshots within the same 875 s wait budget.
Both CPU idle samples are still required.

Copy both /data/local/tmp/mid4x10-vm-check and mid4x10-vm-join from
the same guest. Supply all logcat segments in order.

```sh
python3 -B polaroid/check_wifi_guest.py --after-boot "$CHECK" "$CONSOLE" "$JOIN" "$OLDEST_LOG" "$LATEST_LOG"
```

This includes the DHCP and ping checks. In one ARM boot the two
samples recorded 1393/4075 and 2132/4275 idle ticks after user 0
broadcast completion. Wi-Fi enabled, acquired a fresh lease and
received the local echo reply. An additional private IPv6 diagnostic
could not find a reverse route. No HTTP request was sent.

### Isolated HTTP peer

First run the [two-guest Linux smoke test](peer.md). For Android, append `--after-boot --http-peer` to
the join service command. Keep the CPU and broadcast gate above.
The client at /system/bin/mid4x10-vm-http6 must use the dedicated
peer fixture. It runs only after a successful local echo and writes
fixed markers to http6.events. A missing client or failed request
does not overwrite the DHCP or ping result.

```sh
python3 -B polaroid/check_wifi_guest.py --after-boot "$CHECK" \
    --http-peer "$PEER_PROOF" "$CONSOLE" "$JOIN" "$OLDEST_LOG" "$LATEST_LOG"
```

Collect the separate peer proof from the same run. The checker requires
the verified response marker in the shell log after the echo reply,
the client's exact two-line result and the peer's listen and reply
markers. These files contain no run identifier. Never mix captures.
This checks a fixed IPv6 link-local request, without DNS, TLS or
Internet access.

In a full Android run, the original medium missed frames with randomized
source addresses. Mapping the automatic radios by their hwsim transmitter
IDs eliminated those warnings. Android connected and received the DHCP
ACK. It installed the address and entered ConnectedState. About 35 s
after association the supplicant logged a local disconnect with reason
4. The subsequent echo failed and the HTTP client did not run. The
strict retained-lease check correctly rejected this trace.

Only the optional HTTP mode now polls every two seconds after the
connection request. With both `--after-boot` and `--http-peer` the guest
also queries status once immediately. The media variant checks Launcher3
focus immediately before falling back to its eight delayed retries.
The scan delay and acceptance checks remain unchanged.

In the next two-guest run the Android framework completed DHCP after
the user 0 broadcast. The ping from wlan0 to the test AP succeeded.
The full checker passed without `--http-peer` and failed with it.
The second guest was associated and listening. The client recorded
`client-exit-71` and SELinux denied the shell domain read access to
the sysfs model file. The guard stopped the client before any HTTP
request. Keep the guest check, the radio count and enforcing mode.
Do not grant shell general read access to sysfs.

Restage the VM policy sources before the HTTP test. The VM-only
`vendor_mid4x10_vm_model` type labels the device tree model file.
The new shell rule grants only open and read on this type. The AP
and DHCP domains already have the required sysfs_type access.
The physical product excludes this policy directory. The same guard
still checks the exact model, marker and two hwsim interfaces.

Run `audit_image.py --variant vm --policy-inputs` on the staged image.
The first Wi-Fi base failed recompilation despite matching stored
digest pairs. Restoring four damaged one-byte inputs allowed secilc
to reproduce its original binary policy byte for byte. The candidate
compiled with assertion checking and passed checkpolicy and
sepolicy-analyze on the corresponding AOSP neverallow source inputs.
Applying release assertions directly to the userdebug binary produced
the same 6,154 differences on the control and candidate. That comparison
does not establish release compliance.

The optional client preserves its exit codes and two success lines.
On failure it can now report the operation and numeric errno or a
fixed address selection error. The host tests simulate each network
operation. No interface address or response body is logged.

With the model label and a 300 TU AP beacon interval, Android completed
DHCP and local echo after the user 0 broadcast. The first snapshot
confirmed both before the HTTP evidence reached disk. The subsequent
snapshot passed `peer_http` with the exact request and eight-byte body
verified across both guests. The supplicant then reported a local
disconnect, reason 4, 636 ms after the verified response. The full
retained-lease check correctly failed. The radio backend reported no
queue overflow. Neither the disconnect cause nor Internet connectivity
is established by this exchange.

For a longer observation append `--link-window` to the `--http-peer`
command above. Keep collecting logs after the HTTP test ends. The extra
check requires at least five minutes of Android WifiScoreCard signal
polls after the verified response, with the original system server,
stable scorecard ID, lab BSSID, assigned IPv4 address and COMPLETED state.
Gaps above 15 seconds, repeated or backward poll timestamps and subsequent
supplicant disconnects or reconnections invalidate the observation. Use
ordered logs from one boot with a stable guest clock, within one year.
These samples do not prove continuous data transfer.

A repeat with extra mac80211 and hwsim tracing and the original 500 ms
probe budget passed DHCP, ping, independent peer HTTP and lease retention.
The last poll in one snapshot was 299.853 seconds after HTTP. It correctly
failed the additional window check. The next snapshot passed at 312.233
seconds. Several post-scan checks received acknowledgments. Tracing itself
can change scheduling. This result cannot explain the earlier disconnect
or establish a fix for the uninstrumented system.

A fresh guest with the original kernel modules, radio backend and system
image repeated the full test without the extra tracing. The last matching
station poll was 305.863 seconds after the HTTP response. Both runs also
passed the separate Android Bluetooth ON check in the same boot. Neither
run measured simultaneous Bluetooth payload traffic or physical radios.

### WPA2 on the Android station

Use the [matched Android files and peer](peer.md#matching-android-17-guest)
with a fresh after-boot guest. Add `--wpa2` to the guest checker. For
example, after setting the positional parameters to the rotated logcat
paths from oldest to newest, run

~~~sh
python3 -B polaroid/check_wifi_guest.py --wpa2 --no-iwifi \
    --after-boot "$CHECK_DIR" --http-peer "$PEER_PROOF" \
    "$CONSOLE" "$JOIN" "$@"
~~~

The default still expects the original open profile. The protected
check requires the WPA_PSK profile and the Android supplicant's
association, RSN third handshake message and CCMP negotiation for
both pairwise and group traffic on the same lab BSSID. It rejects a
WPA handshake, a stale negotiation before a disconnect and a key
event from another PID. The NetworkStack and shell checks still apply.
With `--link-window`, every poll must report WifiInfo security type 2
for PSK. The open test continues to require type 0.

The first enforcing Android 17 ARMv7 run completed the user 0 broadcast
and idle gate. The Wi-Fi AIDL supplicant reported RSN and negotiated
CCMP for both keys. The station and the independent ARM peer each
reported messages 1 and 2 twice, then 3 and 4 once. The peer checker
allows complete 1/2 retries only before message 3. It still requires a
single association and an exact HTTP exchange.

NetworkStack completed initial DHCP and assigned 192.0.2.2/24. Android
entered ConnectedState 780 ms after the ACK confirmation. Two subsequent
signal polls showed PSK and the assigned address. The shell began echo
7.430 seconds after confirmation. The supplicant reported beacon loss at
9.326 seconds and a local disconnect with reason 4 at 10.040 seconds.
The echo marker recorded failure. The peer was listening but received
no HTTP request. The complete run fails lease retention as expected.

The framework requested power saving after the ACK and the supplicant
reported an external scan before the loss. Neither proves causality.
An earlier RCU stall during system service startup ended well before
the Wi-Fi request. No physical radio was involved.

A second fresh Android VM used the same system image, AP credentials,
peer and radio backend with diagnostic mac80211 and hwsim modules.
After BOOT_COMPLETED and the idle gate the AIDL supplicant negotiated
WPA2-PSK and CCMP. NetworkStack finished initial DHCP and Android
entered ConnectedState. The IPv4 echo succeeded. The independent ARM
server verified the exact IPv6 HTTP request and the Android client
verified the response. The first snapshot had the server reply but
lacked the Android HTTP markers. A later snapshot passed the full
`--wpa2 --no-iwifi --after-boot --http-peer` check.

For the optional test in test_wifi_guest.py, export WIFI_WPA2_CONSOLE,
WIFI_WPA2_FOLDER, WIFI_WPA2_PEER and WIFI_WPA2_LOGS using the same
layout as the open capture. The two sets are independent. The protected
test also requires rejection by the default open checker. Set `WIFI_WPA2_WINDOW=1`
to require the five-minute link check too. Leave it unset for older
HTTP captures.

Neither protected VM loaded the virtual Bluetooth transport. The
Bluetooth test controller exited with status 1. These runs cannot
establish coexistence, physical RTL8723BS operation or Internet access.

The 2,700-second host budget included boot. We ended the second VM at
about 2,678 seconds. The exported data partition still had journaled
updates. Before journal replay, logcat stopped before the Android HTTP
confirmation. Replaying only the ext4 journal on a disposable copy
restored it and confirmed the live observations. The recovered logs
passed all protected HTTP checks. Adding `--link-window` failed only
that extra check. There were 86 matching signal polls over 267.439
seconds after HTTP, at most 5.343 seconds apart, with no disconnect.

The driver logged six positive ACK notifications following post-scan
probes with the original 500 ms timer. One arrived 644.124 ms after
arming. The simulated driver's TX status for the corresponding awake
frame appeared 647.170 ms after submission, in a batch with four other
frames. The notification itself has no frame ID. Neither timing proves
which frame triggered it or why the earlier untraced run disconnected.

### Five minutes on WPA2 without driver tracing

The third Android 17 boot used the original uninstrumented radio modules,
the same private system image and peer, fresh guest data and a 5,400 s
host timeout. We stopped it after about 46 minutes. Initial DHCP, the
IPv4 echo and the eight-byte IPv6 HTTP exchange passed after the boot
broadcast. The independent ARM peer then exited. The AP stayed up.
The recovered log passed `--wpa2 --no-iwifi --after-boot` with
`--http-peer` and `--link-window` together.

The checker now reports station poll count, elapsed seconds since HTTP
and maximum interval (including time to first poll) for coherent traces.
It still requires at least 300 seconds with gaps of at most 15 seconds.
The final log had 109 PSK polls over 335.426337 s, maximum gap 3.303128 s.
The earlier 267.438526 s trace still failed only the duration check.
These polls establish continued association to the simulated AP.
They do not measure sustained throughput or explain the first disconnect.
This run also omitted virtual Bluetooth and used VKMS for display.
