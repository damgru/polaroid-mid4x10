# Disposable DW QEMU snapshot only. Never accept a disk or a path from the caller.
set -eu
[ "$#" = 0 ]
[ "$(getprop ro.boot.mid4x10_lab)" = public-loop ]
[ "$(getprop ro.product.vendor.device)" = mid4x10 ]
[ "$(getprop ro.build.type)" = userdebug ]
[ "$(getprop ro.build.version.sdk)" = 37 ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(am get-current-user)" = 0 ]
[ -n "${BOOTCLASSPATH:-}" ] && [ -n "${DEX2OATBOOTCLASSPATH:-}" ] || {
    echo MID4X10-public-missing-classpath
    exit 1
}
echo MID4X10-public-guest
# sm starts a new ART process on every call. Keep diagnostics off stdout
# because the caller validates captured disk and volume lists byte for byte.
exec 3>&2
run_sm() {
    limit=$1
    shift
    echo "MID-sm-start $1" >&3
    timeout "$limit" sm "$@" || {
        status=$?
        echo "MID-sm-failed $1 $status" >&3
        return "$status"
    }
    echo "MID-sm-ok $1" >&3
}
disks=$(run_sm 180 list-disks)
volumes=$(run_sm 180 list-volumes public)
[ -z "$disks$volumes" ] || {
    echo MID-sm-existing-media
    exit 1
}
case "$(getprop persist.sys.virtual_disk)" in
    ''|false|0) ;;
    *) exit 1 ;;
esac
trap 'run_sm 180 set-virtual-disk false' EXIT
run_sm 180 set-virtual-disk true
echo MID4X10-public-created
for i in $(seq 1 25); do
    disk=$(run_sm 180 list-disks)
    [ -z "$disk" ] || break
    sleep 3
done
minor=${disk#disk:7,}
case "$minor" in
    ''|*[!0-9]*|0?*|?????*) exit 1 ;;
esac
[ "$disk" = "disk:7,$minor" ]
[ "$((minor % 8))" = 0 ]
echo MID4X10-public-loop
expected=$(printf 'Disks:\nDiskInfo{%s}:\nflags=ADOPTABLE|SD size=536870912 label=Virtual\nsysPath=/sys/virtual\nVolumes:' "$disk")
for retry in $(seq 1 5); do
    dump=$(dumpsys -t 45 mount)
    actual=$(printf '%s\n' "$dump" | sed -n '/^Disks:$/,/^Volumes:$/p' |
        sed 's/^[[:space:]]*//;s/[[:space:]]*$//;/^$/d;s/flags=SD|ADOPTABLE /flags=ADOPTABLE|SD /')
    [ "$actual" = "$expected" ] && break
    sleep 2
done
[ "$actual" = "$expected" ]
adoptable=$(run_sm 180 list-disks adoptable)
[ "$adoptable" = "$disk" ]
current=$(run_sm 180 list-disks)
[ "$current" = "$disk" ]
echo MID4X10-public-verified
run_sm 240 partition "$disk" public
echo MID4X10-public-partitioned
vol=public:7,$((minor + 1))
wait_state() {
    for attempt in $(seq 1 35); do
        entry=$(run_sm 180 list-volumes public) || return 1
        case "$entry" in
            "$vol $1 "*) return 0 ;;
        esac
        sleep 3
    done
    return 1
}
wait_state mounted
uuid=${entry##* }
[ "$entry" = "$vol mounted $uuid" ]
printf '%s\n' "$uuid" | grep -Eq '^[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}$'
echo MID4X10-public-mounted
exec 2>/dev/null
file=$(mktemp "/storage/$uuid/MID4X10.XXXXXX")
printf 'mid4x10-public\n' > "$file"
sync
echo MID4X10-public-written
run_sm 180 unmount "$vol"
wait_state unmounted
[ "$entry" = "$vol unmounted $uuid" ] || [ "$entry" = "$vol unmounted null" ]
echo MID4X10-public-unmounted
run_sm 180 mount "$vol"
wait_state mounted
[ "$entry" = "$vol mounted $uuid" ]
printf 'mid4x10-public\n' | cmp -s - "$file"
rm "$file"
[ ! -e "$file" ]
echo MID4X10-public-readback
run_sm 180 set-virtual-disk false
trap - EXIT
for retry in $(seq 1 25); do
    disks=$(run_sm 180 list-disks)
    volumes=$(run_sm 180 list-volumes public)
    if [ -z "$disks$volumes" ]; then
        echo MID4X10-public-detached
        exit 0
    fi
    sleep 3
done
exit 1
