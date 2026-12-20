#!/system/bin/sh
# Private offline QEMU fixture only. Do not ship with the product.
umask 077
export PATH=/system/bin
[ "$(id -u)" = 2000 ] && [ "$(id -Z)" = u:r:shell:s0 ] || exit 10
[ "$(getprop sys.boot_completed)" = 1 ] || exit 11
# Fresh /data only. Never reuse an earlier run or follow a pre-existing link.
dir=/data/local/tmp/mid4x10-vm-check
mkdir "$dir" && cd "$dir" || exit 12
printf '%s\n' "$$" >pid || exit 13
getprop sys.boot_completed >boot || exit 14
isolated() {
    set -- /sys/class/ieee80211/phy*
    [ "$#" = 2 ] || return 1
    [ "$(cat /vendor/etc/wifi/mid4x10-vm-hwsim && printf .)" = "$(printf 'mid4x10-disposable-hwsim-v1\n.')" ] &&
        [ -d /sys/devices/virtual/mac80211_hwsim/hwsim0/net/wlan0 ] &&
        [ -d /sys/devices/virtual/mac80211_hwsim/hwsim1/net/wlan1 ]
}
# The service is started on sys.boot_completed, before the broadcast completes.
isolated || exit 16
[ "$(cat /system/etc/mid4x10-disposable-vm && printf .)" = "$(printf 'mid4x10-vm125\n.')" ] || exit 16
case "$(getprop init.svc.wpa_supplicant)" in ''|stopped) ;; *) exit 17 ;; esac
note() {
    read -r elapsed rest < /proc/uptime || return 1
    printf '%s %s\n' "$elapsed" "$1" >>gate.events
}
note service-start || exit 18
n=0
while [ "$n" -lt 35 ]; do
    n=$((n + 1))
    sleep 25 || exit 19
    if timeout -k 3 12 logcat -b system -d -v threadtime -s UserController:I '*:S' 2>/dev/null |
        grep -Eq ' I UserController *: Finished processing BOOT_COMPLETED for u0$'; then
        break
    fi
    [ "$n" -lt 35 ] || { note broadcast-unconfirmed; exit 20; }
done
note broadcast-observed || exit 21
log -p i -t MidWifiGate u0-broadcast-finished || exit 21
# Aggregate CPU counters. Treat I/O wait and steal as busy.
sample() {
    read -r label user nice kernel idle io irq soft steal rest < /proc/stat || return 1
    [ "$label" = cpu ] || return 1
    for v in "$user" "$nice" "$kernel" "$idle" "$io" "$irq" "$soft" "$steal"; do
        case "$v" in ''|*[!0-9]*) return 1 ;; esac
    done
    ticks=$((user + nice + kernel + idle + io + irq + soft + steal))
}
sample || exit 22
quiet=0
n=0
while [ "$quiet" -lt 2 ]; do
    [ "$n" -lt 24 ] || { note cpu-busy; exit 23; }
    n=$((n + 1))
    before=$ticks
    prev=$idle
    sleep 10 || exit 24
    sample || exit 25
    dt=$((ticks - before))
    di=$((idle - prev))
    [ "$dt" -gt 0 ] && [ "$di" -ge 0 ] && [ "$di" -le "$dt" ] || exit 26
    note "idle=$di total=$dt" || exit 27
    if [ $((di * 100)) -ge $((dt * 15)) ]; then
        quiet=$((quiet + 1))
    else
        quiet=0
    fi
done
isolated || exit 28
case "$(getprop init.svc.wpa_supplicant)" in ''|stopped) ;; *) exit 29 ;; esac
note cpu-idle-ready || exit 30
log -p i -t MidWifiGate cpu-idle-ready || exit 30
printf 'ready\n' >gate.tmp && mv gate.tmp gate.ready || exit 31
note enable-request || exit 32
enable=$(timeout -k 5 90 cmd wifi set-wifi-enabled enabled 2>&1)
rc=$?
printf '%s\n' "$rc" >enable.rc
printf '%s\n' "$enable" >enable.out
note "enable-exit=$rc"
exit "$rc"
