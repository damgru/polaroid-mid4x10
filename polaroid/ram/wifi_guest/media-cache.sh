    # Optional A/B trial. Never run this fragment outside a fresh hwsim guest.
    [ "$1" = --after-boot ] && [ "$2" = --http-peer ] && isolated &&
        [ "$(getenforce)" = Enforcing ] || exit 22
    [ "$(timeout 30 cmd device_config get activity_manager max_cached_processes && printf .)" = "$(printf 'null\n.')" ] || exit 23
    timeout 30 cmd device_config put activity_manager max_cached_processes 8 >/dev/null || exit 24
    # The settings listener runs asynchronously. Confirm the effective value.
    for attempt in 1 2 3 4; do
        settings=$(dumpsys -t 25 activity settings) || exit 25
        if [ "$(printf '%s\n' "$settings" | grep '^  CUR_MAX_CACHED_PROCESSES=')" = '  CUR_MAX_CACHED_PROCESSES=8' ]; then
            break
        fi
        [ "$attempt" != 4 ] || exit 26
        sleep 2
    done
    unset settings
    log -p i -t MidVmMedia cache-limit-8 || exit 27
