# Disposable userdebug guest only, after download_probe.bin publish.
set -eu
pkg=org.mid4x10.pickerprobe
apk=/system/etc/MidPicker.bin
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(getprop ro.build.version.sdk)" = 37 ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(am get-current-user)" = 0 ]
[ -s /storage/emulated/0/Download/MID4X10.png ]
case "$1" in
    start)
        found=$(cmd package list packages --user 0 "$pkg")
        [ -z "$found" ]
        cmd package install -R --user 0 -S "$(stat -c %s "$apk")" <"$apk"
        ;;
    verify) ;;
    *) exit 1 ;;
esac
installed=$(cmd package path --user 0 "$pkg")
case "$installed" in package:/data/app/*/base.apk) ;; *) exit 1 ;; esac
cmp "$apk" "${installed#package:}"
if [ "$1" = start ]; then
    cmd activity start -W --user 0 -n "$pkg/org.mid4x10.downloadprobe.Probe"
    exit
fi
pid=$(pidof "$pkg")
logcat -b main -d --pid="$pid" -v raw -s MidPicker:I '*:S' |
    grep -Fx 'Read-only picker grant  ·  57,600 pixels verified'
[ "$(pidof "$pkg")" = "$pid" ]
dumpsys -t 45 window displays | grep -E '^  mCurrentFocus=Window.* u0 org[.]mid4x10[.]pickerprobe/' >/dev/null
echo MID4X10-picker-verified
