"""One private hwsim VM console, copied mid4x10-vm-join folder and uid logcat oldest first.

Require the latest midlab association (open by default, WPA2 with --wpa2), Android DHCP exchange and address
assignment. Use --reconfirm only for a cached INIT-REBOOT lease.
Nothing here proves Internet access, physical Wi-Fi or later uptime.
"""
import argparse
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import re

from check_stock import read_local
from check_wifi import STAMP, SUPPLICANT, analyze, association


STACK = rb"com\.android\.networkstack\.process"
SERVICE = rb"\{com\.android\.networkstack/com\.android\.server\.NetworkStackService\}"
LEASE = rb"[^\r\n]* DHCP server /?192\.0\.2\.1 Vendor info null lease 3600 seconds\b"
REQUEST = rb"Broadcasting DHCPREQUEST ciaddr=0\.0\.0\.0 request=192\.0\.2\.2 serverid=192\.0\.2\.1"
CACHE = (rb"l2key: W[0-9a-f]{16} lease address: /192\.0\.2\.2 lease expiry: ([1-9]\d{12}) "
         rb"current time: ([1-9]\d{12})")
REBOOT = b"Broadcasting DHCPREQUEST ciaddr=0.0.0.0 request=192.0.2.2 serverid=null"
PACKET = (b"Received packet: 02:00:00:00:00:00 ACK: your new IP /192.0.2.2, netmask /255.255.255.0, "
          b"gateways [/192.0.2.1] DNS servers: /192.0.2.1 , lease time 3600, domain null")
ADDRESS = rb"192\.0\.2\.2/24 on ifindex [1-9]\d* flags 0x[0-9A-Fa-f]+ scope 0"


def default_mac80211(console):
    """Require an explicit empty option list, not just missing diagnostic lines."""
    from image_boot import check_hwsim

    try:
        check_hwsim(console)
    except ValueError:
        return False
    command = b"Kernel command line:"
    # Count attempts and acknowledgements across module paths before
    # requiring our exact first-stage pair. Ignore mac80211_hwsim.
    event = rb"(?:Loading module|Loaded kernel module|insmod)\s+(?:\S*/)?mac80211\.ko\b"
    if console.count(command) != 1 or sum(1 for _ in re.finditer(event, console)) != 2:
        return False
    if re.search(rb"mac80211[.](?:beacon[-_]loss[-_]count|probe[-_]wait[-_]ms|max[-_](?:probe|nullfunc)[-_]tries)=",
                 console):
        return False
    load = re.search(rb"^\[ *\d+\.\d{6}\] init: Loading module /lib/modules/mac80211\.ko with args ''\r?$",
                     console, re.M)
    loaded = re.search(rb"^(?:\[ *\d+\.\d{6}\] )?init: Loaded kernel module /lib/modules/mac80211\.ko\r?$",
                       console, re.M)
    return (load is not None and loaded is not None
            and console.index(command) < console.index(b"Loaded kernel module /lib/modules/libarc4.ko")
            < load.start() < loaded.start())


def fixture(console):
    names = (b"wpa_supplicant", b"mid4x10-vm-ap", b"mid4x10-vm-lease", b"mid4x10-vm-join")
    offsets, pids = [], []
    for name in names:
        starts = list(re.finditer(rb"init: \.\.\. started service '" + name + rb"' has pid ([1-9]\d*)\b", console))
        offsets.append(starts[0].start() if len(starts) == 1 else -1)
        pids.append(starts[0][1] if len(starts) == 1 else b"")
    sta, ap, lease, join = offsets
    result = {"ap_started": 0 <= sta < ap, "lease_started": 0 <= ap < lease,
              "join_started": 0 <= ap < join, "distinct_services": len(set(pids)) == 4 and all(pids)}
    for key in ("ap", "lease"):
        service = b"'mid4x10-vm-" + key.encode() + b"'"
        result[key + "_running"] = result[key + "_started"] and not re.search(
            rb"init: (?:Service |Sending SIG\w+ to service )" + service + rb" \(pid ", console)
    exits = re.findall(rb"init: Service 'mid4x10-vm-join' \(pid (\d+)\) ([^\r\n]*)", console)
    result["join_success"] = (len(exits) == 1 and exits[0][0] == pids[-1]
                              and console.index(b"init: Service 'mid4x10-vm-join' (pid ") > max(join, lease)
                              and exits[0][1].startswith(b"exited with status 0 oneshot "))
    return result


def exchange(console, log, *, reconfirm=False, echo=False, wpa2=False):
    """Tie all DHCP stages to one NetworkStack thread following the last association."""
    steps = ("cached_lease", "reboot_request", "packet_ack") if reconfirm else ("discover", "offer", "request")
    checks = dict.fromkeys(("stack_bound", "ap_seen", "midlab_link", *steps, "ack",
                            "wlan0_address", "lease_retained", "framework_ip", "connected_state"), False)
    if wpa2:
        checks["wpa2_ccmp"] = False
    if echo:
        checks["echo_after_dhcp"] = False
    servers = re.findall(STAMP + rb"(?:root|0) +\d+ +\d+ I Zygote +: System server process "
                         rb"([1-9]\d*) has been created\b", log, re.M)
    if len(servers) != 1:
        return checks
    system = STAMP + rb"1000 +" + servers[0] + rb" +\d+ I "
    starts = list(re.finditer(system + rb"am_proc_start: \[0,([1-9]\d*),1073," + STACK
                              + rb",bound-service," + SERVICE + rb"\]\r?$", log, re.M))
    if len(starts) != 1:
        return checks
    pid = starts[0][1]
    bound = re.compile(system + rb"am_proc_bound: \[0," + pid + b"," + STACK + rb"\]\r?$", re.M)
    match = bound.search(log, starts[0].end())
    if not match or re.search(system + rb"am_(?:proc_died|crash|anr): \[(?:0,\d+|\d+,0),"
                              + STACK + rb"[,\]]", log, re.M):
        return checks
    checks["stack_bound"] = True
    stations = SUPPLICANT.findall(console)
    if len(stations) != 1:
        return checks
    wpa = STAMP + rb"(?:wifi|1010) +" + stations[0] + rb" +\d+ "
    discoveries = list(re.finditer(wpa + rb"D wpa_supplicant: wlan0: BSS: Add new id \d+ "
                                    rb"BSSID (\S+) SSID 'midlab' freq 2412\b", log, re.M))
    checks["ap_seen"] = bool(discoveries)
    if not association(console, log):
        return checks
    links = list(re.finditer(wpa + rb"I wpa_supplicant: wlan0: CTRL-EVENT-CONNECTED ([^\r\n]*)", log, re.M))
    if not links or links[-1].start() < match.end():
        return checks
    security = b"WPA_PSK" if wpa2 else b"NONE"
    peer = re.match(rb"- Connection to (\S+) completed \[id=\d+ id_str=[^ ]*%5C%22midlab%5C%22"
                    + security + b"%22", links[-1][1])
    if not peer or not any(m[1] == peer[1] and m.end() < links[-1].start() for m in discoveries):
        return checks
    checks["midlab_link"] = True
    if wpa2:
        # Android PSK profiles allow WPA and RSN. Match the RSN-specific
        # third message in the same association as the CCMP result.
        ap = b"02:00:00:00:01:00"
        first = next(m.end() for m in discoveries if m[1] == peer[1])
        events = re.findall(wpa + rb"I wpa_supplicant: wlan0: (Associated with [^\r\n]*|"
                            rb"(?:WPA|RSN): RX message 3 of [^\r\n]*|"
                            rb"WPA: Key negotiation completed with [^\r\n]*|"
                            rb"CTRL-EVENT-(?:CONNECTED|DISCONNECTED) [^\r\n]*)",
                            log[max(first, match.end()):links[-1].start()], re.M)
        if peer[1] != ap or events[-3:] != [
                b"Associated with " + ap,
                b"RSN: RX message 3 of 4-Way Handshake from " + ap + b" (ver=2)",
                b"WPA: Key negotiation completed with " + ap + b" [PTK=CCMP GTK=CCMP]"]:
            return checks
        checks["wpa2_ccmp"] = True
    net = STAMP + rb"1073 +" + pid + rb" +([1-9]\d*) D (DhcpClient|IpClient/wlan0) *: ([^\r\n]*)"
    stage, thread = 0, None
    for row in re.compile(net, re.M).finditer(log, links[-1].end()):
        tid, tag, msg = row.groups()
        if tag == b"IpClient/wlan0":
            if re.fullmatch(rb"interfaceLinkStateChanged: ifindex \d+ down", msg):
                return checks
            if msg.startswith(b"addressRemoved: 192.0.2.2/"):
                return checks
            if stage == 4 and tid == thread and re.fullmatch(b"addressUpdated: " + ADDRESS, msg):
                if not checks["wlan0_address"]:
                    address_end = row.end()
                checks["wlan0_address"] = True
            continue
        if reconfirm:
            # DhcpInitRebootState skips DISCOVER/OFFER and omits option 54.
            if msg.startswith(b"l2key:"):
                cache = re.fullmatch(CACHE, msg)
                if stage or not cache or not 0 < int(cache[1]) - int(cache[2]) <= 3600000:
                    return checks
                thread, stage = tid, 1
                checks["cached_lease"] = True
            elif msg.startswith((b"Broadcasting DHCPDISCOVER", b"Got pending lease:")):
                return checks
            elif msg.startswith(b"Broadcasting DHCPREQUEST"):
                if tid != thread or stage != 1 or msg != REBOOT:
                    return checks
                stage = 2
                checks["reboot_request"] = True
            elif msg.startswith(b"Received packet:"):
                if tid != thread or stage != 2 or msg != PACKET:
                    return checks
                stage = 3
                checks["packet_ack"] = True
            elif tid != thread:
                continue
        elif msg == b"Broadcasting DHCPDISCOVER":
            if stage > 1:
                return checks
            thread, stage = tid, 1
            checks["discover"] = True
        elif tid != thread:
            continue
        elif stage == 1 and re.match(b"Got pending lease: " + LEASE, msg):
            stage = 2
            checks["offer"] = True
        elif stage == 2 and re.fullmatch(REQUEST, msg):
            stage = 3
            checks["request"] = True
        if stage == 3 and re.match(b"Confirmed lease: " + LEASE, msg):
            stage = 4
            checks["ack"] = True
            ack_end = row.end()
        elif msg.startswith((b"doQuit", b"onQuitting", b"Lease expired!", b"IP address conflict",
                             b"DHCP Packet Handler stopped", b"Confirmed lease:", b"Broadcasting DHCPDECLINE")):
            return checks
    if not checks["wlan0_address"]:
        return checks
    checks["lease_retained"] = True
    client = (STAMP + rb"1000 +" + servers[0] + rb" +(\d+) D WifiClientModeImpl\[(\d+):wlan0\]: +([^\r\n]*)")
    manager = None
    for row in re.compile(client, re.M).finditer(log, ack_end):
        tid, instance, msg = row.groups()
        if msg == b"link address 192.0.2.2/24":
            checks["framework_ip"] = True
            manager = tid, instance
            checks["connected_state"] = False
        elif msg.startswith((b"Enter DisconnectedState", b"Enter DisconnectingState", b"link address ")):
            return dict(checks, connected_state=False)
        elif re.fullmatch(rb"Enter ConnectedState mScreenOn=(?:true|false)", msg):
            checks["connected_state"] = manager == (tid, instance)
            connected_end = row.end()
    if echo and checks["connected_state"]:
        events = re.findall(STAMP + rb"(?:shell|2000) +[1-9]\d* +[1-9]\d* I MidVmEcho *: wlan0-(start|reply)\r?$",
                            log[max(connected_end, address_end):], re.M)
        checks["echo_after_dhcp"] = events == [b"start", b"reply"]
    return checks


def marker(folder, name, value):
    path = folder / name
    return (not folder.is_symlink() and not path.is_symlink() and path.is_file() and path.stat().st_size == len(value) + 1
            and read_local(path, 64) == value + b"\n")


def http_peer(log, folder, proof):
    """Match both disposable guests' fixed markers after the local echo."""
    messages = re.findall(
        STAMP + rb"(?:shell|2000) +[1-9]\d* +[1-9]\d* I (MidVmEcho|MidVmHTTP) *: ([^\r\n]*)\r?$",
        log, re.M)
    return (messages == [(b"MidVmEcho", b"wlan0-start"), (b"MidVmEcho", b"wlan0-reply"),
                         (b"MidVmHTTP", b"wlan0-verified")]
            and marker(folder, "http6.events", b"peer-forward-present\npeer-http-verified")
            and marker(proof.parent, proof.name, b"peer-listening\npeer-replied"))


def netd_alerts(log):
    """Check netd setup and refresh only. This does not prove event delivery."""
    root = STAMP + rb"(?:root|0) +([1-9]\d*) +[1-9]\d* +"
    if re.search(root + rb"[WEF] [^\r\n]*(?:quota2|xt_quota|qlog quota socket)", log, re.M):
        return False
    alert = b"bandwidthSetGlobalAlert(2097152)"
    # ConnectivityService.getIdleTimerLabel uses netId on this product.
    # Older, filtered traces only recorded the first network's timer (100).
    assignment = re.compile(rb"networkAddInterface\(([1-9]\d{2,4}), wlan0\)")
    has_assignment = re.search(rb"netd *: networkAddInterface\([^\r\n)]*, wlan0\)", log)
    network = None if has_assignment else b"100"
    calls = (root + rb"(\w) netd *: (bandwidthSetGlobalAlert\([^\r\n)]*\)|"
             rb"networkAddInterface\([^\r\n)]*, wlan0\)|"
             rb"idletimerAddInterface\(wlan0,[^\r\n)]*\))([^\r\n]*)")
    pids, alerts = set(), set()
    added = False
    for row in re.finditer(calls, log, re.M):
        pid, level, call, result = row.groups()
        if level != b"I" or not re.fullmatch(rb" <\d+(?:\.\d+)?ms>", result):
            return False
        pids.add(pid)
        if call == alert:
            # Rotated log fragments may overlap. Count each call only once.
            alerts.add(row[0])
        elif match := assignment.fullmatch(call):
            if int(match[1]) > 65535 or network not in (None, match[1]):
                return False
            network = match[1]
        elif network and call == b"idletimerAddInterface(wlan0, 15, " + network + b")":
            added = True
        else:
            return False
    return len(pids) == 1 and len(alerts) >= 2 and added


def media_peer(transcript):
    """Match the independent ARM station's handshake and WebM transfer."""
    from ram.wifi_guest.peer import check_wpa2
    lines = transcript.splitlines()
    expected = [b"PEER134 listening", b"PEER134 exact request and reply",
                b"PEER134 media listening", b"PEER134 media complete", b"PEER134 PASS 0"]
    if ([line for line in lines if line.startswith(b"PEER134")] != expected
            or b"Kernel panic" in transcript):
        return False
    try:
        check_wpa2(lines, expected[-2])
    except ValueError:
        return False
    return True


def media_launch(log):
    """Reject early or repeated launches. Retain the old quiet-boot check on the prefix."""
    shell = STAMP + rb"(?:shell|2000) +[1-9]\d* +[1-9]\d* I "
    phases = list(re.finditer(shell + rb"(MidVmHTTP *: wlan0-verified|MidVmMedia *: permission-(?:granted|unavailable)|"
                              rb"VMcheck *: starting web video probe after BOOT_COMPLETED)\r?$", log, re.M))
    if [m[1].split(b":")[0].strip() for m in phases] != [b"MidVmHTTP", b"MidVmMedia", b"VMcheck"]:
        return None
    if b"MidVmMedia: launch-failed" in log:
        return None
    return phases[-1].start()


def isolated_renderer(console, log):
    """Require the probe's isolated child to start without a content capture denial."""
    if any(re.search(rb"avc: +denied [^\r\n]*content_capture", data) for data in (console, log)):
        return False
    system = STAMP + rb"1000 +([1-9]\d*) +[1-9]\d* I "
    service = rb"org\.chromium\.content\.app\.SandboxedProcessService\d+:\d+"
    child = rb"com\.android\.webview:sandboxed_process\d+:"
    starts = list(re.finditer(system + rb"am_proc_start *: \[0,([1-9]\d*),(99\d{3}),("
                              + child + rb"(" + service + rb")),bound-service,"
                              rb"\{org\.mid4x10\.webprobe/\5\}\]\r?$", log, re.M))
    if len(starts) != 1 or log.count(b"Creating new ChildProcessService pid=") != 1:
        return False
    start = starts[0]
    server, pid, uid, name, _ = start.groups()
    bound = re.search(STAMP + rb"1000 +" + server + rb" +\d+ I am_proc_bound *: \[0,"
                      + pid + b"," + re.escape(name) + rb"\]\r?$", log, re.M)
    main = STAMP + uid + rb" +" + pid + rb" +" + pid + rb" I "
    created = re.search(main + rb"cr_ChildProcessService: Creating new ChildProcessService pid="
                        + pid + rb"\r?$", log, re.M)
    lookup = re.search(main + rb"service_manager_slow *: \[\d+,content_capture\]", log, re.M)
    return bool(bound and created and not lookup and server != pid
                and start.end() < bound.start() < created.start())


def peer_audio_services(console, log):
    """A restarted service may recover in time to satisfy the player."""
    from check_framework_boot import service_pid
    services = (b"audioserver", b"vendor.audio-hal-aidl", b"vendor.audio-effect-hal-aidl")
    try:
        pids = {service_pid(console, name) for name in services}
    except ValueError:
        return False
    return len(pids) == len(services) and all(
        b"TimeCheck timeout for IAudio" not in data and b"audioserver_binder_timeout:" not in data
        for data in (console, log))


def peer_memfd(console, log):
    """Check policy selection and audio denials independently of media activity."""
    from tee_webvideo import check_audio_memory
    if re.findall(rb"SELinux: +policy capability memfd_class=(\d+)\r?$", console, re.M) != [b"1"]:
        return False
    try:
        check_audio_memory(console)
        check_audio_memory(log)
    except ValueError:
        return False
    return True


def peer_range(log, transcript, *, cache_limit=False):
    """Correlate the independent four-byte read. It never proves playback."""
    launch = media_launch(log)
    if launch is None:
        return False
    shell = STAMP + rb"(?:shell|2000) +\d+ +\d+ I "
    home = list(re.finditer(shell + rb"MidVmMedia *: home-focused\r?$", log, re.M))
    request = list(re.finditer(shell + rb"MidWifiGate *: connect-request\r?$", log, re.M))
    if (len(home) != 1 or len(request) != 1 or not home[0].start() < request[0].start() < launch
            or b"home-unconfirmed" in log):
        return False
    if cache_limit:
        limits = list(re.finditer(shell + rb"MidVmMedia *: cache-limit-(\d+)\r?$", log, re.M))
        if (len(limits) != 1 or limits[0][1] != b"8"
                or not home[0].end() < limits[0].start() < request[0].start()):
            return False
    starts = list(re.finditer(STAMP + rb"1000 +\d+ +\d+ I am_proc_start *: "
                              rb"\[0,([1-9]\d*),(1\d{4}),org\.mid4x10\.webprobe,", log, re.M))
    events = list(re.finditer(STAMP + rb"(\S+) +(\d+) +([1-9]\d*) I MidVideoDiag *: "
                              rb"PEER_RANGE_(\w+)\r?$", log, re.M))
    if len(starts) != 1 or [e[4] for e in events] != [b"START", b"EBML"]:
        return False
    pid, uid = starts[0].groups()
    if (not launch < starts[0].start() < events[0].start()
            or events[0][3] == pid or events[0][3] != events[1][3]
            or any((e[1], e[2]) != (uid, pid) for e in events)):
        return False
    stages = [line for line in transcript.splitlines() if line.startswith((b"PEER134", b"MEDIA "))]
    return stages[:8] == [b"PEER134 listening", b"PEER134 exact request and reply",
                          b"PEER134 media listening", b"MEDIA accepted", b"MEDIA source-ok",
                          b"MEDIA headers", b"MEDIA reply-206", b"MEDIA partial-body"]


def link_samples(log, *, wpa2=False):
    """Return count, elapsed time and longest gap, or None for inconsistent evidence."""
    servers = re.findall(STAMP + rb"(?:root|0) +\d+ +\d+ I Zygote +: System server process "
                         rb"([1-9]\d*) has been created\b", log, re.M)
    replies = list(re.finditer(STAMP + rb"(?:shell|2000) +\d+ +\d+ I MidVmHTTP *: wlan0-verified\r?$",
                               log, re.M))
    if len(servers) != 1 or len(replies) != 1:
        return None
    tail = log[replies[0].end():]
    if re.search(STAMP + rb"(?:wifi|1010) +\d+ +\d+ \w wpa_supplicant *: wlan0: CTRL-EVENT-"
                 rb"(?:CONNECTED|DISCONNECTED)\b", tail, re.M):
        return None

    def stamp(row):
        # Logcat has no year. Reject ambiguous New Year transitions.
        prefix = row[0].split(b" ", 2)
        return datetime.strptime("2000-" + b" ".join(prefix[:2]).decode("ascii"), "%Y-%m-%d %H:%M:%S.%f")

    poll = STAMP + rb"1000 +" + servers[0] + rb" +\d+ D WifiScoreCard *: BSSID update SIGNAL_POLL ([^\r\n]*)"
    security = b"2" if wpa2 else b"0"  # WifiInfo.SECURITY_TYPE_PSK or OPEN
    identity = None
    count = 0
    longest = timedelta(0)
    try:
        start = previous = stamp(replies[0])
        for row in re.finditer(poll, tail, re.M):
            state = re.match(rb'ID: (-?\d+) SSID: "midlab", BSSID: 02:00:00:00:01:00, MAC: <none>, '
                             rb'IP: /192\.0\.2\.2, Security type: '
                             + security + rb', Supplicant state: COMPLETED,', row[1])
            current = stamp(row)
            if (not state or identity not in (None, state[1])
                    or not previous < current <= previous + timedelta(seconds=15)):
                return None
            longest = max(longest, current - previous)
            count += 1
            identity, previous = state[1], current
    except ValueError:
        return None
    return count, previous - start, longest


def link_window(log, *, wpa2=False, report=False):
    """Five minutes of Android station polls after HTTP in the single-AP lab."""
    samples = link_samples(log, wpa2=wpa2)
    if samples is None:
        return False
    count, elapsed, longest = samples
    if report:
        print(f"Station polls: {count}, elapsed {elapsed.total_seconds():.6f}s, "
              f"max gap {longest.total_seconds():.6f}s")
    return elapsed >= timedelta(minutes=5)


def ipclient_status(folder, checks):
    """Report a narrow event ordering separately from the DHCP verdict."""
    if all(ok for key, ok in checks.items() if key not in ("shell_echo", "echo_after_dhcp", "peer_http")):
        return "dhcp-confirmed"
    events = folder / "ipclient.events"
    address = folder / "ipv4"
    required = ("join_success", "shell_request", "shell_link", "stack_bound", "ap_seen")
    if (not all(checks[key] for key in required) or checks["ack"] or checks["connected_state"]
            or address.exists() or address.is_symlink()
            or folder.is_symlink() or events.is_symlink()):
        return "inconclusive"
    try:
        data = read_local(events, 8192)
    except (OSError, ValueError):
        return "inconclusive"
    # A single start avoids assigning a delayed event to the wrong attempt.
    if re.fullmatch(rb"(?:CMD_STOP\n)*CMD_START\nEVENT_PROVISIONING_TIMEOUT\n"
                    rb"(?:CMD_PRE_DHCP_ACTION\n)+", data):
        return "timeout-before-pre-dhcp"
    return "inconclusive"


def quiet_samples(data):
    lines = data.splitlines()
    if not 7 <= len(lines) <= 29 or not data.endswith(b'\n'):
        return False
    if not all(re.fullmatch(rb'[0-9]{1,9}\.[0-9]{2} .+', t) for t in lines):
        return False
    times = [Decimal(t.split()[0].decode()) for t in lines]
    labels = [t.split(b' ', 1)[1] for t in lines]
    if (times != sorted(times) or labels[:2] != [b'service-start', b'broadcast-observed']
            or labels[-3:] != [b'cpu-idle-ready', b'enable-request', b'enable-exit=0']):
        return False
    quiet = 0
    for i, label in enumerate(labels[2:-3], 2):
        sample = re.fullmatch(rb'idle=(\d{1,12}) total=(\d{1,12})', label)
        if not sample or quiet == 2 or times[i] - times[i-1] < Decimal('9.9'):
            return False
        idle, total = map(int, sample.groups())
        if not 0 <= idle <= total or total == 0:
            return False
        quiet = quiet + 1 if idle * 100 >= 15 * total else 0
    return quiet == 2


def after_boot(console, log, folder):
    """Match the isolated enable request and connect sequence against guest uptime."""
    if (folder.is_symlink() or not marker(folder, "gate.ready", b"ready")
            or not marker(folder, "enable.rc", b"0")
            or not quiet_samples(read_local(folder / "gate.events", 4096))):
        return False
    # dex2oat comments can name the installed APK even when it never ran.
    if (b"started service 'mid4x10-audio-" in console or b" I MidWebProbe" in log
            or re.search(rb"am_proc_(?:start|bound): [^\n]*org\.mid4x10\.webprobe\b", log)):
        return False
    servers = re.findall(STAMP + rb"(?:root|0) +\d+ +\d+ I Zygote +: System server process "
                         rb"([1-9]\d*) has been created\b", log, re.M)
    if len(servers) != 1:
        return False
    system = STAMP + rb"1000 +" + servers[0] + rb" +\d+ I "
    tag = STAMP + rb"(?:shell|2000) +\d+ +\d+ I MidWifiGate *: "
    pos = 0
    for pattern in (
            system + rb"UserController: Finished processing BOOT_COMPLETED for u0\r?$",
            tag + rb"u0-broadcast-finished\r?$",
            tag + rb"cpu-idle-ready\r?$",
            system + rb"WifiService: setWifiEnabled package=com\.android\.shell uid=2000 enable=true\b",
            tag + rb"connect-request\r?$",
            system + rb"WifiService: connect uid=2000 uidToUse=2000 packageNameToUse=com\.android\.shell\b"):
        matches = list(re.finditer(pattern, log, re.M))
        if len(matches) != 1 or matches[0].start() < pos:
            return False
        pos = matches[0].end()
    return b"Broadcasting DHCPDISCOVER" in log[pos:]


def assess(console, log, folder, *, reconfirm=False, echo=False, wpa2=False):
    checks = analyze(console, log)
    checks.update(fixture(console))
    checks.update(exchange(console, log, reconfirm=reconfirm, echo=echo, wpa2=wpa2))
    if echo:
        checks["shell_echo"] = marker(folder, "echo4", b"replied")
    for key, name, value in (("shell_request", "request", b"0"), ("shell_link", "state", b"associated"),
                             ("shell_address", "ipv4", b"assigned")):
        checks[key] = marker(folder, name, value)
    return checks


def no_iwifi_branch(console, log):
    """Require AOSP's explicit STA path for devices without the vendor IWifi HAL."""
    servers = re.findall(STAMP + rb"(?:root|0) +\d+ +\d+ I Zygote +: System server process "
                         rb"([1-9]\d*) has been created\b", log, re.M)
    if len(servers) != 1:
        return False
    prefix = STAMP + rb"1000 +" + servers[0] + rb" +\d+ I WifiNative *: "
    events = re.findall(prefix + rb"Vendor Hal not supported, ignoring (start|createStaIface)\.\r?$",
                        log, re.M)
    positive = re.compile(rb"servicemanager: Caller\([^\r\n]*\) Found "
                          rb"android\.hardware\.wifi\.IWifi/default in (?:device|framework) VINTF manifest\.")
    return events == [b"start", b"createStaIface"] and not positive.search(console + b"\n" + log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("join_dir", type=Path)
    parser.add_argument("logcat", nargs="+", type=Path)
    parser.add_argument("--default-mac80211", action="store_true",
                        help="Require a first-stage mac80211 load without timing overrides")
    parser.add_argument("--wpa2", action="store_true",
                        help="Require a WPA_PSK profile, RSN handshake and CCMP on the lab AP")
    parser.add_argument("--reconfirm", action="store_true",
                        help="Require a cached INIT-REBOOT request and packet ACK instead of initial DHCP")
    parser.add_argument("--echo", action="store_true",
                        help="Also require a local wlan0 ICMP reply after DHCP in the same VM")
    parser.add_argument("--ipclient", action="store_true",
                        help="Also explain the optional wlan0 event snapshot without changing the verdict")
    parser.add_argument("--after-boot", type=Path, metavar="CHECK_DIR",
                        help="Require a quiet post-broadcast enable, fresh DHCP and ping")
    parser.add_argument("--http-peer", type=Path, metavar="PEER_PROOF",
                        help="Also require a ping and verified HTTP response from a second ARM guest")
    parser.add_argument("--link-window", action="store_true",
                        help="Require five minutes of completed station polls after --http-peer")
    parser.add_argument("--netd-alerts", action="store_true",
                        help="Require successful 2 MiB global alert setup, refresh and wlan0 idle timer setup")
    parser.add_argument("--no-iwifi", action="store_true",
                        help="Also require WifiNative's explicit STA fallback when vendor IWifi is unsupported")
    parser.add_argument("--isolated-renderer", action="store_true",
                        help="Check isolated WebView child startup and content capture denials")
    parser.add_argument("--peer-memfd", action="store_true",
                        help="Require memfd_class, no audio write denials and uninterrupted audio services")
    parser.add_argument("--peer-play-first", action="store_true",
                        help="Require the peer player that waits for playing before sampling")
    parser.add_argument("--cache-limit", action="store_true",
                        help="Require effective cache limit before the peer network request")
    parser.add_argument("--peer-range", action="store_true",
                        help="Also require home focus and the independent EBML range check")
    parser.add_argument("--webview-peer", type=Path, metavar="PEER_LOG",
                        help="Also require WebM delivery by this WPA2 peer and WebView window and Opus evidence")
    args = parser.parse_args()
    if args.isolated_renderer and not args.webview_peer:
        parser.error("--isolated-renderer requires --webview-peer")
    if args.peer_memfd and not args.webview_peer:
        parser.error("--peer-memfd requires --webview-peer")
    if args.peer_play_first and not args.webview_peer:
        parser.error("--peer-play-first requires --webview-peer")
    if args.cache_limit and not args.peer_range:
        parser.error("--cache-limit requires --peer-range")
    if args.peer_range and not args.webview_peer:
        parser.error("--peer-range requires --webview-peer")
    if args.webview_peer and not (args.wpa2 and args.after_boot and args.http_peer):
        parser.error("--webview-peer requires --wpa2 --after-boot and --http-peer")
    if args.link_window and not args.http_peer:
        parser.error("--link-window requires --http-peer")
    if args.after_boot and args.reconfirm:
        parser.error("--after-boot requires a fresh lease")
    try:
        console = read_local(args.console, 64 << 20)
        traces = [read_local(p, 8 << 20) for p in args.logcat if not p.is_file() or p.stat().st_size]
        log = b"\n".join(traces)
        checks = assess(console, log, args.join_dir, reconfirm=args.reconfirm, wpa2=args.wpa2,
                        echo=args.echo or args.after_boot is not None or args.http_peer is not None)
        if args.default_mac80211:
            checks["default_mac80211"] = default_mac80211(console)
        if args.webview_peer:
            from check_webview_probe import video_passed
            launch = media_launch(log)
            checks["after_boot"] = launch is not None and after_boot(console, log[:launch], args.after_boot)
            transcript = read_local(args.webview_peer, 8 << 20)
            checks["peer_media"] = media_peer(transcript)
            if args.isolated_renderer:
                checks["isolated_renderer"] = isolated_renderer(console, log)
            if args.peer_memfd:
                checks["peer_memfd"] = peer_memfd(console, log)
                checks["peer_audio_services"] = peer_audio_services(console, log)
            if args.peer_range:
                checks["peer_range"] = peer_range(log, transcript, cache_limit=args.cache_limit)
            checks["webview_peer"] = video_passed(log, peer=True, peer_play_first=args.peer_play_first)
        elif args.after_boot:
            checks["after_boot"] = after_boot(console, log, args.after_boot)
        if args.http_peer:
            checks["peer_http"] = http_peer(log, args.join_dir, args.http_peer)
        if args.netd_alerts:
            checks["netd_alerts"] = netd_alerts(log)
        if args.no_iwifi:
            checks["no_iwifi_branch"] = no_iwifi_branch(console, log)
    except (ValueError, OSError):
        parser.error("Cannot read private input")
    if args.ipclient:
        print("IpClient:", ipclient_status(args.join_dir, checks))
    if args.link_window:
        checks["link_window"] = link_window(log, wpa2=args.wpa2, report=True)
    print("Confirmed:", ", ".join(key for key in checks if checks[key]) or "-")
    print("Missing or failed:", ", ".join(key for key in checks if not checks[key]) or "-")
    raise SystemExit(0 if all(checks.values()) else 2)
