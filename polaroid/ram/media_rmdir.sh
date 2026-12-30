# Only in a fresh disposable QEMU snapshot. Discard the snapshot on any failure.
set -eu
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(getprop ro.product.device)" = mid4x10 ]
[ "$(getprop ro.build.version.sdk)" = 37 ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(am get-current-user)" = 0 ]
[ -n "${BOOTCLASSPATH:-}" ] && [ -n "${DEX2OATBOOTCLASSPATH:-}" ] || exit 1
grep -q ' /storage/emulated fuse ' /proc/mounts
base=/storage/emulated/0/Download
dir=$(mktemp -d "$base/mid4x10.XXXXXXXX")
peer=$(mktemp -d "$base/mid4x10.XXXXXXXX")
printf 'keep' > "$peer/control.txt"

row() {
    content query --uri content://media/external_primary/file --projection _id \
        --where "_data='$1'"
}
indexed() {
    value=$(row "$1")
    case "$value" in
        "Row: 0 _id="*) id=${value#*=} ;;
        *) return 1 ;;
    esac
    case "$id" in ''|*[!0-9]*) return 1 ;; esac
    echo "$id"
}
remove_empty() {
    rmdir "$1"
    [ ! -e "$1" ]
    for attempt in 1 2 3 4 5; do
        sleep 2
        value=$(row "$1")
        if [ "$value" = "No result found." ]; then return 0; fi
    done
    echo MID4X10-rmdir-stale
    return 1
}

for round in 1 2; do
    if [ "$round" = 2 ]; then mkdir "$dir"; fi
    printf 'sample' > "$dir/test.txt"
    sleep 8
    original=$(indexed "$dir")
    if [ "$round" = 1 ]; then control=$(indexed "$peer"); fi
    if rmdir "$dir" 2>/dev/null; then exit 1; fi
    sleep 2
    [ "$(cat "$dir/test.txt")" = sample ]
    [ "$(indexed "$dir")" = "$original" ]
    echo "MID4X10-rmdir-nonempty $round"
    rm "$dir/test.txt"
    remove_empty "$dir"
    [ "$(cat "$peer/control.txt")" = keep ]
    [ "$(indexed "$peer")" = "$control" ]
    echo "MID4X10-rmdir-removed $round"
done
rm "$peer/control.txt"
remove_empty "$peer"
echo MID4X10-rmdir-pass
