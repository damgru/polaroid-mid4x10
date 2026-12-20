#!/system/bin/sh
# Passive USB state in an isolated disposable VM. Never initiate any connection.
umask 077
export PATH=/system/bin
[ "$(id -u)" = 2000 ] && [ "$(id -Z)" = u:r:shell:s0 ] || exit 10
[ "$(getprop sys.boot_completed)" = 1 ] || exit 11
[ "$(getenforce)" = Enforcing ] || exit 12
[ "$(cat /system/etc/mid4x10-disposable-vm && printf .)" = "$(printf 'mid4x10-vm183\n.')" ] || exit 13
dir=/data/local/tmp/mid4x10-vm-check
mkdir "$dir" && cd "$dir" || exit 14
printf '%s\n' "$$" >pid || exit 15
getprop sys.boot_completed >boot || exit 16
snapshot() {
    local name="$1" key value status
    for key in sys.usb.controller sys.usb.configfs sys.usb.config sys.usb.state init.svc.adbd ro.adb.secure ro.secure ro.debuggable service.adb.tcp.port; do
        value=$(getprop "$key") || return 1
        printf '%s=%s\n' "$key" "$value" || return 1
    done >"$name.props.tmp" || return 1
    mv "$name.props.tmp" "$name.props" || return 1
    timeout -k 5 150 dumpsys -t 135 usb >"$name.tmp" 2>"$name.err"
    status=$?
    mv "$name.tmp" "$name" || return 1
    printf '%s\n' "$status" >"$name.rc" || return 1
    sha256sum "$name" "$name.props" "$name.err" "$name.rc" >"$name.sha256.tmp" &&
        mv "$name.sha256.tmp" "$name.sha256" || return 1
    if [ "$status" -ne 0 ] || [ ! -s "$name" ] || [ -s "$name.err" ] || ! grep -q '[^[:space:]]' "$name" || grep -qiE 'permission denial|can.t find service|dump timeout' "$name"; then
        log -t VMcheck "$name snapshot invalid rc=$status"
        return 1
    fi
    log -t VMcheck "$name snapshot verified rc=$status"
}
first=0
snapshot usb || first=17
n=0
while [ "$n" -lt 48 ]; do
    if logcat -b system -d -s UserController:I '*:S' 2>/dev/null | grep -qF 'Finished processing BOOT_COMPLETED for u0'; then
        log -t VMcheck 'boot broadcast finished'
        snapshot usb.after || exit 18
        exit "$first"
    fi
    n=$((n+1))
    sleep 20
done
log -t VMcheck 'boot broadcast timeout'
exit 19
