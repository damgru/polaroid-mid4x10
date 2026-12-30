# Run twice on the same disposable QEMU snapshot, first publish, then remove.
set -eu
pkg=org.mid4x10.downloadprobe
apk=/system/etc/MidDownload.bin
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(getprop ro.build.version.sdk)" = 37 ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(am get-current-user)" = 0 ]
dir=/storage/emulated/0/Download
file=$dir/MID4X10.png
[ -d "$dir" ]
case "$1" in
    publish)
        [ ! -e "$file" ]
        echo MID4X10-download-publish
        found=$(cmd package list packages --user 0 "$pkg")
        [ -z "$found" ]
        cmd package install -R --user 0 -S "$(stat -c %s "$apk")" <"$apk"
        remove=false
        expected=published
        ;;
    remove)
        [ -s "$file" ]
        echo MID4X10-download-remove
        remove=true
        expected=deleted
        ;;
    *) exit 1 ;;
esac
installed=$(cmd package path --user 0 "$pkg")
case "$installed" in package:/data/app/*/base.apk) ;; *) exit 1 ;; esac
cmp "$apk" "${installed#package:}"
cmd activity force-stop --user 0 "$pkg"
if pidof "$pkg" >/dev/null; then exit 1; fi
cmd activity start -W --user 0 -n "$pkg/.Probe" --ez remove "$remove"
pid=$(pidof "$pkg")
echo "MID4X10-download-pid=$pid"
for round in 1 2 3 4 5 6 7 8 9 10 11 12; do
    if logcat -b main -d --pid="$pid" -v raw -s MidDownload:I '*:S' | grep -Fx "$expected pixels=57600"; then
        [ "$(pidof "$pkg")" = "$pid" ]
        dumpsys -t 45 window displays | grep -E '^  mCurrentFocus=Window.* u0 org[.]mid4x10[.]downloadprobe/' >/dev/null
        [ -d "$dir" ]
        if [ "$remove" = true ]; then
            [ ! -e "$file" ]
        else
            [ -s "$file" ]
        fi
        echo "MID4X10-download-$expected"
        exit 0
    fi
    sleep 5
done
exit 1
