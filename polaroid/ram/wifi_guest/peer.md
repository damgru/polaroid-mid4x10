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

## Matching Android 17 guest

Pass both `--wpa2 --android-pair` on a new run to prepare the protected
version of the [after-boot HTTP fixture](README.md). The preflight uses
two minimal Linux guests. After their HTTP check succeeds, the runner
writes two private replacements under `WORK/android/`.

| File | Destination inside the disposable Android VM |
| --- | --- |
| mid4x10-vm-ap.conf | /vendor/etc/wifi/mid4x10-vm-ap.conf |
| mid4x10-vm-join.sh | /system/etc/mid4x10-vm-join.sh |

Install the two files together in a fresh image, preserving owner, mode
and SELinux labels. Keep the existing guarded AP, DHCP service, Wi-Fi
AIDL supplicant and post-broadcast shell gate. Use the same run's
`peer.gz` for the independent station. Do not start `dut.gz` alongside
Android. Android now provides the two radios previously used by that
guest. Use a new private medium socket and separate logs for this boot.

The generator uses a fresh 32-character hexadecimal passphrase. Android
receives it through `cmd wifi connect-network`. The standalone test
supplicant has passphrase support disabled, so the AP and peer receive
the corresponding 256-bit PSK for midlab. The AP uses a 300 TU beacon
interval. The data partition, shell script, AP configuration, logs and
both initramfs files may contain credentials. Keep them private and
never copy the fixture to the tablet.

Omitting both switches retains the open network. Using only `--wpa2`
retains the diskless test without any Android staging. An older runner
must be updated before using the pair option. Mixing open and protected
profiles or combining credentials from separate runs prevents association.

## Binary range transfer

Use FFmpeg with libvpx-vp9 and libopus and a new private directory.

~~~sh
python3 -B "$D/wifi_guest/peer.py" "$AOSP" "$PRODUCT" "$KERNEL_OUT" \
    "$W/wpa/src/wpa_supplicant/wpa_supplicant" "$W/media" --wpa2 --webm
~~~

The builder generates the WebView probe's four-second sRGB tile and tone
clip, checks the decoded frames and PCM length on the host and compiles
two fixed HTTP/1.1 exchanges into both guests. The client requests byte
4096 through the end, then bytes 0 through 4095 on a fresh TCP connection.
It checks each 206 response including headers, binary body and EOF.
The server accepts only these requests in this order.

The ARM pair verified all 25,730 bytes in this run. Encoded sizes may
vary with FFmpeg. This measures transport only. Android playback and
Internet access are separate tests. The new option requires both helpers
from this build and cannot be combined with Android staging. Without
`--webm` the helpers still use the original eight-byte HTTP/1.0 exchange.

## WebView over the protected lab network

Build both endpoints together in new private directories. Run the APK
builder from the project root using the same product as the test VM.

~~~sh
python3 -B "$D/wifi_guest/peer.py" "$AOSP" "$PRODUCT" "$KERNEL_OUT" \
    "$W/wpa/src/wpa_supplicant/wpa_supplicant" "$W/player" \
    --wpa2 --android-pair --webview-peer
python3 -B polaroid/android/build_webview_probe.py "$AOSP" "$PRODUCT" \
    "$W/player-apk" --video-window-peer
~~~

First the diskless pair tests IPv6 HTTP, then a separate IPv4 request for
the entire WebM with an open-ended range. The diskless client compares
every byte. The server binds to wlan0 at 192.0.2.3 port 18081 and accepts
only the lab client at 192.0.2.2. Its single resource supports full GETs
and one range per GET. It allows up to 32 connections and waits up to
1,200 seconds for playback startup, then 60 seconds for retries.

For Android use the two generated replacements described above and
replace /system/app/MidWebProbe/MidWebProbe.apk on a disposable image
with the new APK. Preserve labels and modes. Use fresh data. Start the
matching peer.gz on the private medium when the Android AP starts.
The join script requests local network permission and launches VIDEO
only after successful DHCP, echo and IPv6 HTTP. The new APK contains
the player script without any movie. It binds to the lab Wi-Fi network
and requests /fixture.webm. Older APKs and plain Android staging files
remain usable for their original tests and cannot verify this mode.

The current peer APK waits up to 60 seconds for Android to report
192.0.2.2/24 on wlan0 without an HTTP proxy. A successful process bind
starts the range check and player once. A timeout reports `FAIL Wi-Fi binding`.
After binding, losing that network reports `FAIL Wi-Fi lost` and invalid
link properties report `FAIL Wi-Fi link changed`. The player never retries
on a different network. Host tests exercise delayed address assignment
and loss. In a fresh two-guest WPA2 run with `--hwsim-slow-guest` the callback build completed
the header check and full WebM transfer. The isolated renderer presented
both window patterns. Android reported active playback, time advancement
and Opus decode without an audio service restart. The checker accepted
the recovered logs and independent peer transcript and rejected the same
run as quiet HTTP or unprotected Wi-Fi. The gallery shows this run.
Network loss was injected only in host tests. The earlier measurements
below predate this callback change.

For the combined check add `--webview-peer "$W/player-boot/peer.log"`
to check_wifi_guest.py with `--wpa2`, `--after-boot` and `--http-peer`.
Use the independent server transcript from this Android boot, never the
diskless rehearsal. The checker requires a protected transfer, a complete
server write, the Android activity after IPv6 HTTP, both window patterns,
an active media callback and Opus decode. Local HTTP playback markers
are rejected. This does not test Internet access, Chrome or YouTube.

To replay a protected play-first run in the batch suite, set
WIFI_WPA2_FOLDER to the recovered directory, WIFI_WPA2_CONSOLE to
the console file, WIFI_WPA2_LOGS to the colon-separated logcat files
(oldest first), WIFI_WPA2_PEER to the HTTP proof and WIFI_WPA2_MEDIA
to the raw peer log from that same run. Run from the repository root.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_wifi_guest.GuestTests.test_protected_android_http
```

This variant also requires netd alerts, byte ranges, an isolated
renderer and uninterrupted audio services. Leave WIFI_WPA2_MEDIA
unset for the original quiet HTTP fixture. The quiet check rejects
a run that started WebView.

The first Android media run lost beacons, disconnected locally with
reason 4 and associated again. DHCP and echo passed after reconnection.
The independent peer also disconnected during negotiation and later
reported its listener. Android recorded ECONNREFUSED on the IPv6
connect, so WebView never launched. The clocks do not establish the
exact order of the listener and connect across guests.

Only the generated media script now allows up to three further attempts
four seconds apart on that exact refusal before any HTTP request was
sent. Each attempt rechecks isolation and the echo result. Permission
errors, timeouts and response errors do not trigger retries. The peer
checker still rejects disconnections before transfer.

On the second Android boot the DHCP, echo, initial IPv6 transfer and
permission grant all succeeded without a retry. The application started.
About 10.85 s later the station reported beacon loss and disconnected
locally with reason 4. Android then excluded the lab SSID from automatic
selection because it has no Internet access. The WebView provider
initialized, but the JavaScript query ran in an error document.
The peer never logged a complete movie write. The general boot checker
also reported a denied SELinux lookup for content_capture by isolated_app.
No evidence ties that lookup to the radio failure.

The peer APK now intercepts the exact main document GET and supplies the
packaged player explicitly. Only the movie GET goes to the second guest.
The PLAYER_PAGE and PEER_REQUEST messages distinguish those requests.
For a separate diagnostic run, add `--hwsim-long-probe` alongside
`--wifi-hwsim` in image_boot.py. It requests and checks a mac80211
probe wait of 3,000 ms on the Android VM, compared to the kernel default
of 500 ms. This option cannot select the physical radio. It leaves the
peer unchanged. Record the setting with results and repeat at the default
before inferring stability. A change of outcome with both the new APK
and this option cannot establish the cause of the earlier failure.

In the third boot the kernel confirmed the 3,000 ms option. DHCP, echo,
the IPv6 request and the local network grant succeeded. Android loaded
the packaged page. WebView intercepted the movie GET 149.29 s after
activity startup. The player reached the 600 s timeout without metadata.
The server logged its IPv4 listener but no complete WebM response.
The interceptor alone cannot show whether TCP reached the server.

Before the timeout Android had recorded 187 matching PSK polls over
620.802291 seconds from the IPv6 reply with a maximum gap of 13.135888
seconds. About 14.76 s after the timeout the station disconnected with
local reason 4. The full log failed both the link and playback checks.
The separate SELinux content_capture denial recurred. At this point only local playback had been captured.

Subsequent builds log fixed MEDIA stages for accept, expected source,
completed headers, selected response, write failure and partial bodies.
The APK records numeric WebView network and HTTP errors for the movie
only. No request headers or URLs are copied into these diagnostics.

In the fourth attempt the station lost beacons and disconnected with
local reason 4 after DHCP but before the echo succeeded. The launch guard
did not start WebView. No media request was expected in this run.

In a separate [Settings run](../../gallery/README.md#ustawienia-sieci-na-vkms)
with the ARM IDLETIMER patch and the same 3,000 ms diagnostic probe wait,
netd successfully added the wlan0 timer. Android exchanged the small
IPv6 HTTP response with the other station. The link still failed about
181 s later with local reason 4. netd removed the timer successfully.
The full link check fails after the disconnect. A successful response
does not establish sustained connectivity. The separate 2 MiB global
bandwidth alert returned error 121. This run did not launch WebView.

### Isolating screen state, transport and playback

With the quota module present, netd installed and refreshed the 2 MiB
alert and added the wlan0 idle timer. The WebView activity was stopped
behind [Keyguard](../../gallery/lock-wifi.png). The packaged page loaded,
but the movie request came **44.51 seconds after** the local reason 4
disconnect. Chromium reported socket error 64. No full response was seen.

Rebuild both the peer-mode APK and the VM join script. On the isolated
Enforcing guest the script checks that user 0 is the only user and has
credential type NONE. It requests dismissal once and requires Launcher3
focus before connecting. A missing or ambiguous lock dump ends the test.
This step applies only to the protected VM media test.

Compare two fresh boots with the same system image and independent peers.
Use `--wifi-hwsim` alone for the control. For the diagnostic boot add
`--hwsim-slow-guest` to image_boot.py. It checks that mac80211 loaded
with `beacon_loss_count=50 probe_wait_ms=15000`. It cannot be combined
with `--hwsim-long-probe`. The physical radio settings are unchanged.

In the reduced-observation ARMv7 control, Android loaded mac80211
with an empty argument list. The first disk sample followed AP startup
by 150 seconds. Times below are relative to the Android supplicant's
connection event in UID logcat.

| Event | Seconds |
| --- | ---: |
| DHCP lease confirmed | 4.347 |
| HTTP response verified on wlan0 | 10.842 |
| Beacon loss | 18.496 |
| Local disconnect, reason 4 | 24.394 |
| Video activity start | 40.266 |
| Wi-Fi binding failed | 100.404 |

The peer confirmed the initial request and reply and opened the media
listener. The app could not bind to Wi-Fi and did not start a video
transfer. The end-to-end check correctly rejects the lost link. This
trial cannot isolate the cause of the missed beacons. Keep simulated
timing overrides separate from RTL8723BS settings.

Add these options to the existing check_wifi_guest.py media command.

* For the control only, `--default-mac80211` requires one initial kernel
  command line and a timestamped first-stage load of mac80211 with an
  explicitly empty argument list. It rejects probe timing, retry count and beacon
  overrides on the kernel command line, ambiguous loads and missing
  evidence. The test kernel source defaults to seven lost beacon
  intervals and 500 ms for probing. This check covers the module load,
  not subsequent writes to writable parameters or the peer's beacon
  interval. Leave the option out for historical or diagnostic runs.
* `--netd-alerts` checks for the idle timer and two distinct successful
  2 MiB alert calls from one netd process. Delivery of a quota event
  requires a separate test.
* `--peer-range` requires `--webview-peer PEER_LOG`. An app worker
  requests bytes 0 through 3 on the selected Wi-Fi network without a
  proxy, redirects or cache. Match its EBML signature check to the
  server's initial partial 206 response. WebView still downloads the
  movie independently. A successful header check cannot satisfy the
  full response, video or Opus checks.

### Network video and audio memory

Two fresh boots used the same system image, separate peers and isolated
networks. Both reached Launcher3, completed the IPv6 exchange and passed
the timer and quota checks. On default timing the station lost beacons
during the four-byte read. It disconnected locally with reason 4 about
58 s before WebView requested the film. The full link check failed.

With `--hwsim-slow-guest` the guest verified the four EBML bytes. The
server then completed a separate 206 response for the full WebM.
WebView advanced playback time, reached ENDED and matched the first
and last window samples. The test still failed with media inactive.
With memfd_class=0 the enforcing guest denied an app write to the
audioserver_tmpfs control region. Binder returned EPERM and AAudio
failed to open the stream with error -896. OPUS_DECODED alone cannot
prove audio output. There was also an isolated_app content_capture
lookup denial. The full boot audit remains strict about both denials.

For an isolated **precompiled** software userdebug VM, reuse the existing
[policy experiment](../../android/README.md) on a fresh copy. Keep the
same peer APK, join script and kernel. Run from the repository root.

```sh
python3 -B polaroid/prepare_vm_copy.py "$SYSTEM" "$NEW_SYSTEM" --vm-precompiled-memfd "$PRODUCT"
```

This reproduces the original policy, rebuilds with neverallow checks,
and checks the single changed capability bit. Use `--peer-memfd` with
`--webview-peer`, `--peer-range` and `--netd-alerts` for the replay.
It checks the boot capability and audio write denials independently
of the activity verdict. Preserve the separate full boot audit.

Two further boots used identical precompiled userdebug images with
memfd_class=1 and the slow guest timing. Both peers completed a full
206 transfer after the four-byte probe. Both players reported VP9 window
changes, elapsed time, ENDED, active media and decoded Opus. The combined
check with `--peer-memfd` also requires one uninterrupted instance of each
audio service and rejects audio Binder timeouts.

| Trial | AudioTrack frames after resume | Combined Wi-Fi and media check |
| --- | ---: | --- |
| Earlier uninterrupted run | 749,616 | Passed, including audio continuity |
| Concurrent repeat | 731,768 | Failed audio continuity. The player recovered after audioserver restarted. |

The repeat logged a 14,711 ms listAudioPorts transaction and a TimeCheck
abort. Both frame counts are client submissions in bursts of 17,848 frames.
They cannot establish mixer output, gap-free playback or speaker operation.
The full image boot audit failed in both cases on the isolated renderer's
content_capture lookup. Neither run tested Chrome, YouTube or internet access.

### Isolated renderer on Android 17

In both network playback runs the system bound an isolated child of the
WebView provider for MidWebProbe. That child tried to find content_capture
before Chromium created its child service. Android 17 r1 publishes this
Binder service using the two-argument SystemService.publishBinderService
overload, which sets allowIsolated to false. The isolated_app policy also
prohibits finding this service.

In a disposable AOSP tree apply the following change before rebuilding the
product. Use a matching framework JAR and ART boot images together. Preserve
the original build and start with fresh guest data.

```sh
patch_file="$PWD/polaroid/android/mid4x10-isolated-content-capture.patch"
git -C "$AOSP/frameworks/base" apply --check "$patch_file" &&
    git -C "$AOSP/frameworks/base" apply "$patch_file"
```

The change skips scheduling the options callback in isolated processes.
It preserves the initial content capture options, normal app callbacks
and SELinux policy. Add `--isolated-renderer` to the combined media check
for the bundled provider. It matches the bound service and Chromium child
PID and rejects a logged content capture denial or slow lookup in that
child. Keep the complete console and uid logcat from the same boot.
Older providers may log child creation differently. The default checks
remain available without this option.

Two fresh ARM boots passed both the isolated renderer and full boot checks
after this change. With the longer hwsim timeout, playback and the audio
service continuity check passed together (731,180 frames submitted by the
client). At default timing the peer sent the full file but the window
still showed the play button. All 60 window samples missed the expected
color. The disconnect followed the failure by 21 seconds.

### Reusing ARM code after a framework rebuild

Regenerate the preopt files against the new boot image, including custom
Launcher3 and SystemUI builds, the actual Wi-Fi service JAR and APEX
packages. A matching boot checksum alone cannot verify the class loader.
On this software VM the merged AvatarPicker manifest requires
android.test.base before the two optional window libraries. For this
specific stale loader order, create a new private copy with the matching
product tree and host dex2oat available, then audit fresh first-boot UID
logs in chronological order.

```sh
python3 polaroid/prepare_vm_copy.py "$source_raw" "$fixed_raw" --vm-avatar-preopt "$product"
python3 polaroid/check_preopt.py --web-reuse "$logs/logcat.002" "$logs/logcat.001" "$logs/logcat"
```

Include only rotations from that boot. The check rejected 95 valid app
artifacts and one stale AvatarPicker even though ART skipped compilation.
After repair all 96 were current. Of 98 packages, one had no code and only
MidWebProbe ran dex2oat. The 23.1 seconds measured here cover that ART
batch through its last result, excluding the rest of startup.

### Sampling the first displayed network frame

Rebuild the probe with `--video-window-peer` and add `--peer-play-first`
to the combined check to distinguish it from previous APKs. The peer page
starts at reduced speed and waits for the playing event before pausing
for the first sample. The local HTTP control retains its loadeddata path.
The checker requires the mode marker on the launching main thread between
provider selection and VP9 readiness. Only the two actual window samples,
time progression, completed response and Opus checks establish playback.
Existing traces can still be checked without this extra mode flag.

### Measuring memory pressure during playback

Use the original console and UID log rotations from one guest, oldest first.
Supply only nonempty files. Run the combined checks separately to catch
service restarts even when playback succeeds.

```sh
python3 polaroid/check_web_pressure.py "$CONSOLE" "$OLDEST_LOG" "$NEXT_LOG" "$LATEST_LOG"
```

The report counts LMKD kills and sums the victims' reported anonymous
RSS in KiB. It does not measure reclaimed memory. In a run with an audio
server restart, LMKD killed nine processes (211,552 KiB) between WebView
provider selection and VP9 readiness. In the later uninterrupted run with
the isolated renderer fix it killed one (23,740 KiB) in that interval.
Both used the default process budget. Timing and framework differences
prevent attributing the restart to memory pressure alone.

For a separate trial, add `--cache-limit` to the `peer.py` command with
`--webview-peer`, and to `check_wifi_guest.py` with `--peer-range`.
Only the disposable Android guest changes. It requires the device_config
key to be unset, requests a limit of eight cached processes after launcher
focus and checks ActivityManager's effective limit before connecting.
Discard guest data after the run. Keep the product defaults, audio
watchdog and HTTP fixture unchanged for both arms of the comparison.

The [gallery](../../gallery/README.md#webview-przez-wpa2-na-vkms)
shows a later extended-timeout run with the isolated renderer fix and
95 current app artifacts. The combined check passed, including service
continuity. AudioTrack reported 767,464 submitted frames. A concurrent
guest with all 96 artifacts current passed initial HTTP, then reported
beacon loss and an unsuccessful local permission request. The app failed
to bind to Wi-Fi before requesting the movie. Both runs spanned a large
host clock gap. Keep them out of elapsed-time comparisons.

### Network ID and playback result

The new peer player passed both window checks, Opus activity, isolated
renderer and audio continuity with extended radio timing and all 96 app
artifacts current. This guest submitted 767,464 frames after resuming.
The default timing guest reached the four-byte EBML check, then lost the
link with local reason 4 before the full request. That failure leaves
default-timing first-frame behavior unverified.

In the successful run netd destroyed network 100 before assigning wlan0
to 101. With multi-network activity tracking enabled, ConnectivityService
uses the network ID for its idle timer label. The checker now correlates
the 15-second timer with a preceding successful networkAddInterface call
from the same netd process. Filtered historical traces without interface
assignments still require label 100. Both global alert calls remain required.

### Cache and startup experiments

| Extended hwsim trial | LMKD kills from provider to VP9 readiness | Reported anonymous RSS (KiB) | Audio result |
| --- | ---: | ---: | --- |
| Default process budget | 1 | 22,412 | Uninterrupted |
| Eight cached processes | 2 | 47,152 | AudioFlinger createTrack timeout, audioserver restarted |

The second guest confirmed the limit through ActivityManager before
connecting. The player reached the last frame and reported Opus activity
after recovery. The combined check correctly failed audio continuity.
One pair under variable host load cannot establish causation. Keep the
product defaults and retain the original watchdog.

A separate boot with the streaming log reader recorded the end of the
user 0 broadcast at 11:18:09.407 guest time and the shell observation
at 11:18:11.232. The connect request followed launcher focus by 11.614 s,
including the eight-second scan. These are detection intervals only.
SystemUI had already restarted after a content provider ANR during boot.
Check that independently with the same console and UID logs.

```sh
python3 polaroid/check_framework_boot.py --systemui "$CONSOLE" "$OLDEST_LOG" "$NEXT_LOG" "$LATEST_LOG"
```

That guest subsequently passed the combined peer check with
`--peer-play-first` and reused all 96 installed app artifacts. The
independent SystemUI check rejected the second process start. Playback
after recovery does not establish a stable desktop boot.
