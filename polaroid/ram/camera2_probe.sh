# Only in the disposable ARM userdebug VM, launched by the console shell.
set -eu
case "$*" in
    "") set -- ;;
    jpeg) set -- --ez jpeg true ;;
    repeat) set -- --ez repeat true ;;
    *) exit 2 ;;
esac
pkg=org.mid4x10.camera2probe
apk=/system/etc/MidCamera2Probe.bin
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(getprop ro.build.version.sdk)" = 37 ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(am get-current-user)" = 0 ]
[ "$(service check media.camera)" = "Service media.camera: found" ]
[ -z "$(cmd package list packages --user 0 "$pkg")" ]
cmd package install -R --user 0 -S "$(stat -c %s "$apk")" <"$apk"
installed=$(cmd package path --user 0 "$pkg")
case "$installed" in package:/data/app/*/base.apk) ;; *) exit 1 ;; esac
cmp "$apk" "${installed#package:}"
cmd package grant --user 0 "$pkg" android.permission.CAMERA
cmd activity start -W --user 0 -n "$pkg/.Probe" "$@"
pid=$(pidof "$pkg")
echo "MID4X10-camera2-pid=$pid"
