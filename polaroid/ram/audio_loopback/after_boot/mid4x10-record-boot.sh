#!/system/bin/sh
# Private isolated QEMU only. Filter the framework dump in memory.
export PATH=/system/bin
[ "$(id -u)" = 2000 ] && [ "$(id -Z)" = u:r:shell:s0 ] || exit 10
[ "$(getprop sys.boot_completed)" = 1 ] || exit 11
[ -z "$(getprop debug.mid4x10.record_boot)" ] || exit 12
grep -q '^snd_aloop ' /proc/modules || exit 13
grep -q '^Hardware[[:space:]]*: Generic DT based system$' /proc/cpuinfo || exit 14

finished() {
    { timeout -k 5 35 dumpsys -t 25 activity -a broadcasts filter --action android.intent.action.BOOT_COMPLETED 2>/dev/null || echo DUMP_FAILED; } |
    awk '
        /^DUMP_FAILED$/ || /DUMP TIMEOUT|Permission Denial/ { failed = 1 }
        /^[[:space:]]*Historical Broadcast #[0-9]+:$/ { history = 1; next }
        /^[[:space:]]*BroadcastRecord[{]/ {
            record = / android[.]intent[.]action[.]BOOT_COMPLETED\/u0\/0x[0-9a-f]+[}] to user 0$/
            if (record && !history) pending = 1
            record = record && history
            history = intent = owner = 0
            next
        }
        record && $1 == "Intent" {
            intent = ($3 == "act=android.intent.action.BOOT_COMPLETED" && !/ (pkg|cmp)=/)
        }
        record && $1 ~ /^caller=/ { owner = / uid=1000 / }
        record && intent && owner && $1 ~ /^dispatchTime=/ && / finishTime=/ { completed = 1 }
        END { exit !(completed && !failed && !pending) }
    '
}

# Exclude IO wait from idle. Sample aggregate CPU counters across all vCPUs.
sample() {
    read -r label user nice kernel idle io irq soft steal rest < /proc/stat || return 1
    [ "$label" = cpu ] || return 1
    ticks=$((user + nice + kernel + idle + io + irq + soft + steal))
}

# A short initial pause limits polling while user 0 is still locked.
sleep 180 || exit 15
until finished; do sleep 25 || exit 16; done
log -p i -t MidRecordBoot u0-broadcast-finished || exit 17
sample || exit 18
quiet=0
while [ "$quiet" -lt 2 ]; do
    before=$ticks
    prev=$idle
    sleep 10 || exit 19
    sample || exit 20
    if [ "$ticks" -gt "$before" ] && [ $(((idle - prev) * 100)) -ge $(((ticks - before) * 15)) ]; then
        quiet=$((quiet + 1))
    else
        quiet=0
    fi
done
log -p i -t MidRecordBoot cpu-idle-ready || exit 21
setprop debug.mid4x10.record_boot 1 || exit 22
exec /system/bin/mid4x10-audio-play wait
