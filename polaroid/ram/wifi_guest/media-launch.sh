# Inlined only into the protected WebView VM after echo succeeds.
wait_for_peer() {
    retries=0
    while ! (http6) >http6.events; do
        # The peer can regain its link-local address just before listen().
        # Never replay a request after it might have reached the server.
        [ "$retries" -lt 3 ] && [ "$(cat http6.events)" = "peer-forward-present
peer-error-tcp-connect-errno-111
client-exit-13" ] || return 1
        retries=$((retries + 1))
        log -p i -t MidVmMedia peer-refused
        sleep 4 || return 1
    done
}

if wait_for_peer && isolated && [ "$(getenforce)" = Enforcing ]; then
    sleep 6
    if timeout 45 cmd package grant --user 0 org.mid4x10.webprobe android.permission.ACCESS_LOCAL_NETWORK >/dev/null 2>&1; then
        log -p i -t MidVmMedia permission-granted
    else
        log -p i -t MidVmMedia permission-unavailable
    fi
    log -p i -t VMcheck 'starting web video probe after BOOT_COMPLETED'
    timeout 60 cmd activity start --user 0 -n org.mid4x10.webprobe/.Probe -a org.mid4x10.webprobe.VIDEO >/dev/null 2>&1 ||
        log -p e -t MidVmMedia launch-failed
fi
