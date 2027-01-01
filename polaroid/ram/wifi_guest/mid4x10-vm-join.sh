#!/system/bin/sh
# QEMU only. No raw identifiers or network lists are written to logcat.
umask 077
export PATH=/system/bin
[ "$(id -u)" = 2000 ] && [ "$(id -Z)" = u:r:shell:s0 ] || exit 10
[ "$(getprop sys.boot_completed)" = 1 ] || exit 11
# Require both hwsim interfaces and the explicit disposable VM marker.
isolated() {
    set -- /sys/class/ieee80211/phy*
    [ "$#" = 2 ] || return 1
    [ "$(cat /vendor/etc/wifi/mid4x10-vm-hwsim && printf .)" = "$(printf 'mid4x10-disposable-hwsim-v1\n.')" ] &&
        [ -d /sys/devices/virtual/mac80211_hwsim/hwsim0/net/wlan0 ] &&
        [ -d /sys/devices/virtual/mac80211_hwsim/hwsim1/net/wlan1 ]
}
# Do not change the DHCP result if this optional round trip fails.
# The only persisted fields are fixed result tags. Never change routing.
http6() {
    isolated && [ "$(cat echo4)" = replied ] || return 1
    timeout -k 2 35 /system/bin/mid4x10-vm-http6 2>/dev/null || {
        echo "client-exit-$?"
        return 1
    }
    log -p i -t MidVmHTTP wlan0-verified
}

probe() {
    isolated || return 1
    log -p i -t MidVmEcho wlan0-start || return 1
    reply=$(timeout -k 2 15 ping -n -I wlan0 -c 1 -W 8 -s 12 -p 4d494434 192.0.2.1 2>&1) || return 1
    case "$reply" in *'wrong data byte'*) return 1 ;; esac
    printf '%s\n' "$reply" | grep -Exq '20 bytes from 192[.]0[.]2[.]1: icmp_seq=1 ttl=64 time=[0-9]+([.][0-9]+)? ms' || return 1
    log -p i -t MidVmEcho wlan0-reply || return 1
    echo replied >echo4
}
isolated || exit 16
dir=/data/local/tmp/mid4x10-vm-join
mkdir "$dir" && cd "$dir" || exit 12
# Optional exit snapshot. Filter on the pipe before writing any data.
diagnose() {
    [ -f request ] && isolated || return 0
    { timeout -k 5 55 dumpsys -t 45 network_stack 2>/dev/null || echo DUMP_FAILED; } |
        awk '
            /^DUMP_FAILED$/ || /DUMP TIMEOUT|Permission Denial/ { failed = 1 }
            {
                for (i = 2; i <= NF - 2; i++) {
                    if ($i !~ /^wlan[0-9]+\/-?[0-9]+$/) continue
                    if ($i ~ /^wlan0\// && $(i+1) ~ /^-?[0-9]+$/ && $(i+2) ~ /^-?[0-9]+$/ &&
                        $(i-1) ~ /^(CMD_START|CMD_STOP|CMD_PRE_DHCP_ACTION|EVENT_PRE_DHCP_ACTION_COMPLETE|EVENT_DHCPACTION_TIMEOUT|EVENT_PROVISIONING_TIMEOUT|CMD_POST_DHCP_ACTION)$/)
                        if (++n <= 256) events[n] = $(i-1)
                    break
                }
            }
            END {
                if (failed || !n || n > 256) print "unavailable"
                else for (i = 1; i <= n; i++) print events[i]
            }' >ipclient.tmp && mv ipclient.tmp ipclient.events
}
limit=6
if [ "$1" = --after-boot ]; then
    [ "$(cat /data/local/tmp/mid4x10-vm-check/gate.ready && printf .)" = "$(printf 'ready\n.')" ] || exit 17
    isolated || exit 16
    limit=12
    trap diagnose EXIT
elif [ "$1" = --ipclient ]; then
    trap diagnose EXIT
fi
i=0
# Add one immediate status check for the guarded peer trial.
if [ "$1" = --after-boot ] && [ "$2" = --http-peer ]; then i=-1; fi
while [ "$i" -lt "$limit" ]; do
    i=$((i + 1))
    # A status poll can complete just before the framework installs the lease.
    # Keep every delayed retry after the first observation.
    if [ "$1" = --after-boot ] && [ "$2" = --http-peer ] && [ -f request ]; then
        sleep 2
    elif [ "$i" -gt 0 ]; then
        sleep 15
    fi
    associated=0
    status=$(timeout -k 5 45 cmd wifi status 2>&1) || continue
    printf '%s\n' "$status" | grep -qx 'Wifi is enabled' || continue
    if printf '%s\n' "$status" | grep -qx 'Wifi is connected to "midlab"'; then
        associated=1
        # Supplicant completion precedes IP provisioning. Record only the test address match.
        if printf '%s\n' "$status" | grep -Eq '^WifiInfo: SSID: "midlab", .* IP: /?192[.]0[.]2[.]2,'; then
            echo associated >state
            echo assigned >ipv4
            if probe; then
                if [ "$1" = --after-boot ] && [ "$2" = --http-peer ]; then
                    (http6) >http6.events
                fi
            else
                echo failed >echo4
            fi
            exit 0
        fi
        continue
    fi
    printf '%s\n' "$status" | grep -qx 'Wifi is not connected' || continue
    if [ ! -e request ]; then
        isolated || exit 16
        timeout -k 5 45 cmd wifi start-scan >/dev/null 2>&1
        sleep 8
        isolated || exit 16
        if [ "$1" = --after-boot ]; then
            log -p i -t MidWifiGate connect-request || exit 18
        fi
        response=$(timeout -k 5 60 cmd wifi connect-network midlab open -r none 2>&1)
        rc=$?
        printf '%s\n' "$rc" >request
        [ "$rc" = 0 ] || exit 13
        if printf '%s\n' "$response" | grep -q '^Connection failed'; then
            echo rejected >state
            exit 14
        fi
        echo requested >state
    fi
done
if [ "$associated" = 1 ]; then
    echo associated >state
    exit 0
fi
echo unconfirmed >state
exit 15
