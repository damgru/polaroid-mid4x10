# Only for a fresh, disposable MID4X10 QEMU snapshot, after user 0 boots.
set -eu
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(am get-current-user)" = 0 ]
[ -r /system/etc/media-quota.jar ]
if [ -z "${BOOTCLASSPATH:-}" ] || [ -z "${DEX2OATBOOTCLASSPATH:-}" ]; then
    echo "Use a fresh QEMU shell started after classpath initialization" >&2
    exit 1
fi
grep -q ' /storage/emulated fuse ' /proc/mounts
echo MID4X10-media-start
report() {
    CLASSPATH=/system/etc/media-quota.jar app_process /system/bin MediaQuota
}
report
dir=$(mktemp -d /storage/emulated/0/Download/mid4x10.XXXXXXXX)
cleanup() {
    rm -f "$dir/test.txt" "$dir/test.mp3" "$dir/test.mp4" "$dir/test.jpg"
    rmdir "$dir"
    content call --uri content://media --method scan_file --arg "$dir" >/dev/null
}
trap cleanup EXIT
write_sample() {
    file="$dir/test.$1"
    dd if=/dev/zero of="$file" bs=4096 count="$2" 2>/dev/null
    [ "$(stat -c %s "$file")" = "$((4096 * $2))" ]
}
write_sample txt 16
write_sample mp3 32
write_sample mp4 64
write_sample jpg 128
sync
sleep 15
blocks=$(stat -c %b "$dir")
echo "MID4X10-media-directory $blocks"
for ext in txt mp3 mp4 jpg; do
    blocks=$(stat -c %b "$dir/test.$ext")
    echo "MID4X10-media-blocks $ext $blocks"
done
echo MID4X10-media-written
report
rm "$dir/test.mp3" "$dir/test.mp4" "$dir/test.jpg"
sync
sleep 5
echo MID4X10-media-text
report
rm "$dir/test.txt"
sync
sleep 5
echo MID4X10-media-empty
report
rmdir "$dir"
trap - EXIT
[ ! -e "$dir" ]
# FUSE rmdir can leave an indexed row. Refresh just our vanished path.
content call --uri content://media --method scan_file --arg "$dir" >/dev/null
rows=$(content query --uri content://media/external_primary/file --projection _id \
    --where "_data='$dir'")
[ "$rows" = "No result found." ]
sync
sleep 5
echo MID4X10-media-clean
report
