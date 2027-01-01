# Disposable ARM QEMU console only, after boot. No parameters or device selectors.
set -eu
[ "$#" = 0 ]
[ "$(getprop ro.boot.mid4x10_lab)" = provider-restart ]
[ "$(getprop ro.product.vendor.device)" = mid4x10 ]
[ "$(getprop ro.build.type)" = userdebug ]
[ "$(getprop ro.build.version.sdk)" = 37 ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(am get-current-user)" = 0 ]
probe=/system/etc/download_probe.bin
provider=com.android.providers.media.module
sh "$probe" publish
echo MID4X10-download-ok
old=$(pidof "$provider")
case "$old" in ''|*[!0-9]*|0*) exit 1 ;; esac
echo "MID-provider-before=$old"
cmd activity crash --user 0 "$provider"
for attempt in $(seq 1 120); do
    new=$(pidof "$provider" || :)
    case "$new" in ''|*[!0-9]*|0*|"$old") sleep 3; continue ;; esac
    if [ -s /storage/emulated/0/Download/MID4X10.png ]; then
        echo "MID-provider-after=$new"
        sh "$probe" remove
        [ "$(pidof "$provider")" = "$new" ]
        echo MID4X10-download-ok
        exit 0
    fi
    sleep 3
done
exit 1
