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

A successful run proves local association and DHCP assignment for the
observation. It does not establish external connectivity or tablet support.
