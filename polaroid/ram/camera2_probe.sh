# Only in the disposable ARM userdebug VM, launched by the console shell.
set -eu
suite=0
query=0
case "$*" in
    "") set -- ;;
    suite-all) suite=1; query=1; set -- burst jpeg repeat paired window ;;
    suite-query) suite=1; query=1; set -- burst jpeg repeat ;;
    suite) suite=1; set -- burst jpeg repeat ;;
    paired) set -- --ez paired true ;;
    jpeg) set -- --ez jpeg true ;;
    window) set -- --ez window true --ez repeat true ;;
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
existing=$(cmd package list packages --user 0 "$pkg")
[ -z "$existing" ]
cmd package install -R --user 0 -S "$(stat -c %s "$apk")" <"$apk"
installed=$(cmd package path --user 0 "$pkg")
case "$installed" in package:/data/app/*/base.apk) ;; *) exit 1 ;; esac
cmp "$apk" "${installed#package:}"
cmd package grant --user 0 "$pkg" android.permission.CAMERA
launch() {
    if [ "$query" = 1 ]; then set -- --ez query true "$@"; fi
    cmd activity start -W --user 0 -n "$pkg/.Probe" "$@"
    pid=$(pidof "$pkg")
    case "$pid" in ""|*[!0-9]*) exit 1 ;; esac
    echo "MID4X10-camera2-pid=$pid"
}
if [ "$suite" = 0 ]; then
    launch "$@"
    exit 0
fi

# Keep one installation and one camera service, but give each mode a
# fresh process. Filter replayed logcat history to the current launch.
set -o pipefail
previous=
for mode do
    echo "MID4X10-camera2-mode=$mode"
    if [ "$mode" != burst ]; then cmd activity force-stop --user 0 "$pkg"; fi
    case "$mode" in
        burst) launch ;;
        window) launch --ez window true --ez repeat true ;;
        *) launch --ez "$mode" true ;;
    esac
    if [ -z "$previous" ]; then
        filter="/^I\/MidCamera2Probe *[(] *${pid}[)]: START /,\$p"
    else
        # Include teardown errors between the last disconnect and START.
        # Missing history must fail validation rather than hide a gap.
        boundary="^I\/CameraService *[(] *[0-9][0-9]*[)]: disconnect: Disconnected client for camera 1 for PID ${previous}$"
        filter="/$boundary/,\$ { /$boundary/!p; }"
    fi
    timeout 240 logcat -v brief --print -m 1 -e "Disconnected client for camera 1 for PID ${pid}([^0-9]|$)" \
        -s MidCamera2Probe:I CameraService:I MidCameraHAL:E CameraDeviceClient:E \
        Camera3-Device:E Camera3-OutputStream:E AndroidRuntime:E |
        sed -n "$filter"
    previous=$pid
done
echo MID4X10-camera2-suite-end
