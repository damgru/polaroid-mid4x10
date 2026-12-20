"""Read-only acceptance checks for Android radio state."""

import ipaddress


def check(run) -> dict[str, bool]:
    """Return independent, privacy-preserving evidence from fixed shell commands."""
    wifi = run("cmd wifi status | grep -E \"^Wifi is (enabled|disabled)$\"")
    bluetooth = run("dumpsys -t 10 bluetooth_manager | grep -E '^  State:'")
    addresses = run("ip -4 -o addr show dev wlan0")
    routes = run("ip -4 route show table all dev wlan0")

    wifi_enabled = wifi is not None and wifi.strip() == "Wifi is enabled"
    bluetooth_enabled = bluetooth is not None and bluetooth.split() == ["State:", "ON"]

    wlan0_global_ipv4 = False
    if addresses is not None:
        for line in addresses.splitlines():
            fields = line.split()
            if len(fields) < 4 or fields[1:3] != ["wlan0", "inet"] or "scope" not in fields:
                continue
            scope_index = fields.index("scope")
            if scope_index + 1 >= len(fields) or fields[scope_index + 1] != "global":
                continue
            try:
                ipaddress.IPv4Interface(fields[3])
            except ValueError:
                continue
            wlan0_global_ipv4 = True
            break

    # ip may omit the output device when the query already specifies it.
    wifi_default_route = False
    for line in (routes or "").splitlines():
        fields = line.split()
        if fields[:1] == ["default"] and (
                "dev" not in fields or fields[fields.index("dev") + 1:][:1] == ["wlan0"]):
            wifi_default_route = True
            break
    return {
        "radio_wifi_enabled": wifi_enabled,
        "radio_bluetooth_enabled": bluetooth_enabled,
        "radio_wlan0_ipv4": wlan0_global_ipv4,
        "radio_wifi_default_route": wifi_default_route,
    }
