"""Private QEMU-only serial console and secure handoff for the SD slot test."""
from pathlib import Path
import re
import struct
import subprocess

from check_radio import cells
from check_stock import read_local, require
from ram import secure_guest, system_disk
from ram.loop_watch import RCU_STALL
from tee_image import frames, framework_start, verify


def prepare(path, args, *, radio=False, h5=False, vq0=False, rom=0, dual=False, quad=False, isolated=False,
            dw_card=False, crypto=False, power_test=False):
    """Add virtual PL011 and OP-TEE before the loader's final FDT fixups."""
    require(not (dual and quad), "choose a single CPU profile")
    count = 4 if quad else 2 if dual else 1
    if isolated:
        limits = [x for x in args.split() if x.startswith(("maxcpus=", "nr_cpus="))]
        require(limits == ["maxcpus=0", "nr_cpus=1"], "expected boot CPU isolation")
        if dual or quad:
            nodes = [f"cpu@{i}".encode() for i in range(count)]
            require(dw_card and subprocess.check_output(["fdtget", "-l", path, "/cpus"]).split() == nodes,
                    "expected four virtual DW CPUs" if quad else "expected two virtual DW CPUs")
            args = args.replace("maxcpus=0", f"maxcpus={count}").replace("nr_cpus=1", f"nr_cpus={count}")
    limit = f"maxcpus={count if dual or quad else 0}" if isolated else "maxcpus=4"
    require("console=ttyGS0" in args.split() and limit in args.split(), "unexpected SD console or CPU limit")
    clock = "/qemu-clock"
    port = "/uart@9000000"
    phandle = 0x7fff
    gic, = cells(path, "/interrupt-controller@10139000", "phandle")

    def put(node, key, *values):
        strings = isinstance(values[0], str)
        subprocess.run(["fdtput", "-p", "-ts" if strings else "-tu", path, node, key,
                        *map(str, values)], check=True)

    require(not h5 or radio, "virtual H5 requires the radio fixture")
    require(rom in (0, 1) and (not rom or vq0), "invalid VQ0 ROM selection")
    require(not vq0 or h5, "VQ0 requires virtual H5")
    if h5:
        children = subprocess.check_output(["fdtget", "-l", path, "/"], text=True).split()
        require("h5-test" not in children, "unexpected H5 controller")
        put("/h5-test", "compatible", "polaroid,mid4x10-h5-test")
        put("/h5-test/bluetooth", "compatible", "realtek,rtl8723bs-bt")
        put("/h5-test/bluetooth", "max-speed", 1500000)
        if vq0:
            subprocess.run(["fdtput", path, "/h5-test", "polaroid,emulate-vq0"], check=True)
            if rom:
                subprocess.run(["fdtput", path, "/h5-test", "polaroid,rom1"], check=True)
    if crypto:
        require(dw_card, "virtual RNG requires the DW test guest")
        put("/chosen", "mid4x10,virtual-crypto-v1", 0x0b000000)
    require(not power_test or (dw_card and isolated), "DW power test requires isolated DW guest")
    if radio or crypto or power_test:
        # Keep board matching first. The virtual fixtures require dummy-virt.
        compatible = subprocess.check_output(["fdtget", "-ts", path, "/", "compatible"], text=True).split()
        put("/", "compatible", *compatible, "linux,dummy-virt")

    # Leave the board SD host enabled only for the DesignWare model.
    for node in ("/mmc@10214000", "/i2c@2005a000"):
        require(cells(path, node, "reg")[0] == int(node.split("@")[1], 16), "unexpected RK bus")
        if not (dw_card and node == "/mmc@10214000"):
            put(node, "status", "disabled")
    put(clock, "compatible", "fixed-clock")
    put(clock, "#clock-cells", 0)
    put(clock, "clock-frequency", 24000000)
    put(clock, "phandle", phandle)
    put(port, "compatible", "arm,pl011", "arm,primecell")
    put(port, "reg", 0x09000000, 0x1000)
    put(port, "interrupt-parent", gic)
    put(port, "interrupts", 0, 1, 4)
    put(port, "clocks", phandle, phandle)
    put(port, "clock-names", "uartclk", "apb_pclk")
    put("/firmware/optee", "compatible", "linaro,optee-tz")
    put("/firmware/optee", "method", "smc")
    args = args.replace("console=ttyGS0", "console=ttyAMA0,115200n8").replace("maxcpus=4", f"maxcpus={count}")
    return args + " printk.devkmsg=on loglevel=8 panic=1 earlycon=pl011,0x09000000"


def health_modules(build, module, *, pmic_state=None):
    if pmic_state is not None:
        require(pmic_state in ("charge", "discharge"), "unknown AXP192 desktop state")
        require(module.name == "mid4x10_bus_test.ko", "expected virtual AXP192 bus module")
        driver = module.with_name("mid4x10_power.ko")
        require(not module.is_symlink() and not driver.is_symlink(), "unexpected AXP192 symlink")
        bus = read_local(module, 2 << 20)
        monitor = read_local(driver, 2 << 20)
        require(b"linux,dummy-virt\0" in bus and b"/mid4x10-test-bus\0" in bus and
                b"parmtype=discharge:bool\0" in bus and b"polaroid,mid4x10-power\0" in monitor,
                "wrong virtual bus or board monitor")
        options = b"options mid4x10_bus_test discharge=1\n" if pmic_state == "discharge" else b""
        return compact_radio_modules(build, [
            ("lib/modules/" + module.name, 0o100644, bus),
            ("lib/modules/" + driver.name, 0o100644, monitor),
            ("lib/modules/modules.dep", 0o100644, b"mid4x10_bus_test.ko:\nmid4x10_power.ko:\n"),
            ("lib/modules/modules.load", 0o100644, b"mid4x10_bus_test.ko\nmid4x10_power.ko\n"),
            ("lib/modules/modules.options", 0o100644, options)])

    name = "mid4x10_power_test.ko"
    require(module.name == name and not module.is_symlink(), "expected simulated power module")
    data = read_local(module, 2 << 20)
    release = (build / "include/config/kernel.release").read_bytes().strip()
    require(len(data) > 52 and data[:7] == b"\x7fELF\1\1\1" and
            struct.unpack_from("<HH", data, 16) == (1, 40) and b"name=mid4x10_power_test\0" in data and
            b"vermagic=" + release + b" " in data and b"linux,dummy-virt" in data and
            b"MID4X10 simulated AXP192 supplies" in data, "wrong simulated ARM power module")
    return [("lib/modules/" + name, 0o100644, data),
            ("lib/modules/modules.dep", 0o100644, (name + ":\n").encode()),
            ("lib/modules/modules.load", 0o100644, (name + "\n").encode())]


def compact_radio_modules(build, entries):
    """Keep the original Kbuild outputs intact for ARM callback tests."""
    packed = []
    for path, mode, data in entries:
        if path.endswith(".ko"):
            data = subprocess.check_output(["llvm-objcopy", "--strip-debug", "-", "-"], input=data)
        packed.append((path, mode, data))
    check_radio_modules(build, packed)
    return packed


def radio_modules(build, directory, *, h5=None):
    entries = system_disk.input_modules(build, radio=directory, check_radio=True)
    if h5 is not None:
        name = "mid4x10_h5_test.ko"
        require(h5.name == name and not h5.is_symlink(), "expected H5 test module")
        module = read_local(h5, 2 << 20)
        require(b"polaroid,mid4x10-h5-test" in module and b"linux,dummy-virt" in module,
                "missing H5 test platform")
        extra = {"lib/modules/modules.dep": (name + ": hci_uart.ko\n").encode(),
                 "lib/modules/modules.load": (name + "\n").encode()}
        entries = [(path, mode, data + extra.get(path, b"")) for path, mode, data in entries]
        entries.append(("lib/modules/" + name, 0o100644, module))
        if any(path.endswith(".ko") and b".debug_info" in data for path, _, data in entries):
            return compact_radio_modules(build, entries)
    check_radio_modules(build, entries)
    return entries


def check_radio_modules(build, entries):
    release = (build / "include/config/kernel.release").read_bytes().strip()
    for path, _, data in entries:
        if path.endswith(".ko"):
            name = Path(path).stem.replace("-", "_").encode()
            if name == b"r8723bs":
                require(b"alias=sdio:c*v024CdB723*\0" in data, "missing tablet SDIO alias")
            require(len(data) > 52 and data[:7] == b"\x7fELF\1\1\1" and
                    struct.unpack_from("<HH", data, 16) == (1, 40) and
                    b"name=" + name + b"\0" in data and b"vermagic=" + release + b" " in data,
                    "wrong ARM radio module " + path)


def verify_h5(log, *, vq0=False, rom=0):
    require(rom in (0, 1) and (not rom or vq0), "invalid VQ0 ROM selection")
    driver = log.find(b"Loaded kernel module /lib/modules/hci_uart.ko")
    fixture = log.find(b"Loaded kernel module /lib/modules/mid4x10_h5_test.ko")
    ready = log.find(b"started service 'surfaceflinger' has pid ")
    marker = b"MID4X10: H5 SYNC and CONFIG verified"
    require(0 <= driver < fixture < log.find(b"Switching root") < ready and
            log.count(marker) == 1 and driver < log.find(marker) < ready,
            "missing or out-of-order H5 negotiation")
    if vq0:
        fragments, size = ((88, 22071), (96, 24087))[rom]
        reset = (f"MID4X10: H5 VQ0 ROM {rom} verified ({fragments} fragments, {size} bytes), "
                 "HCI reset observed").encode()
        prefix = b"Bluetooth: hci0: RTL: "
        require(log.count(prefix + b"rom_version ") == log.count(b"MID4X10: H5 VQ0 ROM ") == 1,
                "ambiguous H5 VQ0 ROM evidence")
        events = (prefix + f"rom_version status=0 version={rom}".encode(),
                  prefix + b"loading rtl_bt/rtl8723bs_fw.bin",
                  prefix + b"loading rtl_bt/rtl8723bs_config.bin",
                  prefix + f"cfg_sz 67, total sz {size}".encode(), reset)
        pos = log.find(marker)
        for event in events:
            require(log.count(event) == 1 and pos < log.find(event) < ready,
                    "missing or out-of-order H5 VQ0 download and reset")
            pos = log.find(event)
    else:
        require(b"MID4X10: H5 VQ0" not in log and b"Bluetooth: hci0: RTL:" not in log,
                "unexpected VQ0 initialization in H5 handshake-only test")
    require(b"VQ0 mismatch" not in log and b"unexpected H5 startup" not in log,
            "H5 VQ0 peer rejected an exchange")


def check_usb(log):
    from check_usb_manager import check_bind
    from image_boot import check_usb_dummy
    check_usb_dummy(log)
    check_bind(log)
    state = list(re.finditer(rb"^MID4X10-usb=([^\r\n]*)\r*\n", log, re.M))
    require(len(state) == 1 and state[0][1] == b"adb,running,1",
            "missing authenticated ADB state")
    start = list(re.finditer(rb"^MID4X10-usb-start\r*\n", log, re.M))
    require(len(start) == 1 and log.find(b"using dummy_hcd") < start[0].start() < state[0].start(),
            "missing USB report after enumeration")
    report = log[start[0].end():state[0].start()]
    for field in (b"current_functions_applied", b"connected", b"configured"):
        require(re.findall(rb"^      " + field + rb"=([^\r\n]*)\r*$", report, re.M) == [b"true"],
                "unconfirmed USB field " + field.decode())
    # adbd sets up one FunctionFS instance before the host connects.
    # UsbDeviceManager later opens MTP and PTP control endpoints even
    # when only ADB is bound. Match those separately from adbd retries.
    host = log.index(b"using dummy_hcd")
    setup = list(re.finditer(rb"\] read (descriptors|strings)\r*$", log, re.M))
    pair = [b"descriptors", b"strings"]
    require([m[1] for m in setup] in (pair, pair * 3) and
            0 <= log.find(b"init: starting service 'adbd'...") < setup[0].start() < setup[1].end() < host,
            "missing, repeated or out-of-order ADB FunctionFS setup")
    if len(setup) == 6:
        pms = log.find(b"I/boot_progress_pms_ready(")
        ams = log.find(b"I/boot_progress_ams_ready(")
        require(host < pms < setup[2].start() < setup[-1].end() < ams < start[0].start(),
                "unexpected FunctionFS setup outside USB manager startup")
        for idx in (2, 4):
            group = log[setup[idx].end():setup[idx + 1].start()]
            require(group.count(b"] bcdVersion must be") == 1,
                    "unexpected FunctionFS descriptor profile during USB manager startup")
    require(b"init: Service 'adbd' (pid " not in log, "adbd exited")


def check_animation(log):
    launches = list(re.finditer(rb"init: \.\.\. started service 'bootanim' has pid ([1-9]\d*)\b", log))
    require(len(launches) == 1, "expected one boot animation process")
    pattern = (rb"^D/BootAnimation *\( *" + launches[0][1] +
               rb"\): Playing files = /system/media/bootanimation\.zip/pulse, "
               rb"Requested repeat = 0, playUntilComplete = false\r?$")
    require(re.search(pattern, log[launches[0].end():], re.M), "no low-rate boot animation playback")


def check_media_process(log):
    """Require one MediaProvider process through the SD guest's boot callback."""
    package = rb"com\.android\.providers\.media\.module"
    starts = list(re.finditer(rb"^I/am_proc_start\( *(\d+)\): \[0,(\d+),\d+," + package + rb",", log, re.M))
    require(len(starts) == 1, "missing or repeated MediaProvider start")
    server, pid = starts[0].groups()
    child = rb"\( *" + server + rb"\): "
    bound = list(re.finditer(rb"^I/am_proc_bound" + child + rb"\[0," + pid + b"," + package + rb"\]\r?$",
                             log, re.M))
    done = list(secure_guest.boot_callbacks(log, server))
    require(len(bound) == len(done) == 1 and starts[0].end() < bound[0].start() < done[0].start(),
            "missing MediaProvider binding before boot completion")
    require(not re.search(rb"^I/am_proc_died" + child + rb"\[0," + pid + rb",", log, re.M),
            "MediaProvider exited")
    require(b"ANR in com.android.providers.media.module" not in log, "MediaProvider ANR")


def check_media_continuity(log):
    """Keep process survival and successful storage setup as separate requirements."""
    check_media_process(log)
    require(not any(marker in log for marker in (
        b"Failed to mount volume VolumeInfo{emulated;0}", b"Failed to start session: [SessionId: emulated;0",
        b"Failed to notify volume state changed to the Storage Service")), "storage session failure")


def check_dual_monitor(normal, secure, *, quad=False):
    """Require each secure handoff and Linux SMP result from the same test."""
    count = 4 if quad else 2
    handoff = [b"Primary CPU switching to normal world boot"]
    for cpu in range(1, count):
        handoff.extend([f"Secondary CPU {cpu} initializing".encode(),
                        f"Secondary CPU {cpu} switching to normal world boot".encode()])
    for log, markers in (
        (secure, handoff),
        (normal, (b"psci: SMC Calling Convention", b"smp: Bringing up secondary CPUs",
                  f"smp: Brought up 1 node, {count} CPUs".encode(), b"optee: initialized driver")),
    ):
        pos = -1
        for marker in markers:
            require(log.count(marker) == 1 and log.index(marker) > pos,
                    "missing or repeated SMP monitor event: " + marker.decode())
            pos = log.index(marker)
    require(normal.count(b"smp: Brought up ") == 1 and secure.count(b"Secondary CPU ") == 2 * (count - 1),
            "unexpected secondary CPU count")


def check_single_queue(log):
    # ActivityManager dumps both foreground and background BroadcastConstants.
    values = re.findall(rb"^[ \t]*bcast_max_running_process_queues=([^\r\n]*)\r?$", log, re.M)
    require([value.strip() for value in values] == [b"1", b"1"], "unexpected broadcast queue limits")


def check_compact_heap(log):
    from tee_image import HEAP_TARGETS
    expected = b",".join(HEAP_TARGETS[key] for key in
                         (b"dalvik.vm.heapminfree", b"dalvik.vm.heapmaxfree", b"dalvik.vm.heaptargetutilization"))
    require(re.findall(rb"^MID4X10-heap=([^\r\n]*)\r?$", log, re.M) == [expected],
            "missing or incorrect guest ART heap targets")


def fallback_home_ms(log):
    """First boot only. This temporary Settings window does not prove Launcher3."""
    log = log.replace(b"\r", b"")
    ready = re.search(rb"^I/boot_progress_ams_ready\( *(\d+)\): \d+$", log, re.M)
    require(ready, "missing AMS readiness")
    server = rb"\( *" + ready[1] + rb"\): "
    offset = ready.end()

    def event(expr):
        nonlocal offset
        found = re.compile(rb"^I/" + expr + rb"$", re.M).search(log, offset)
        require(found, "missing FallbackHome lifecycle event")
        offset = found.end()
        return found

    pid = event(rb"am_proc_start" + server + rb"\[0,(\d+),1000,com\.android\.settings,top-activity,"
                rb"\{com\.android\.settings/com\.android\.settings\.FallbackHome\}\]")[1]
    require(pid != ready[1], "reused Settings PID")
    event(rb"am_proc_bound" + server + rb"\[0," + pid + rb",com\.android\.settings\]")
    token = event(rb"wm_restart_activity" + server + rb"\[0,(\d+),\d+,com\.android\.settings/\.FallbackHome\]")[1]
    event(rb"wm_on_top_resumed_gained_called\( *" + pid + rb"\): \[" + token +
          rb",com\.android\.settings\.FallbackHome,[^,\]]+\]")
    elapsed = event(rb"wm_activity_launch_time" + server + rb"\[0," + token +
                    rb",com\.android\.settings/\.FallbackHome,(\d+)\]")[1]
    require(not re.search(rb"^I/am_proc_died" + server + rb"\[0," + pid + rb",", log[:offset], re.M),
            "Settings exited during launch")
    check_lvds_renderer(log[:offset])
    return int(elapsed)


def check_screen_hold(log):
    """The VM-only screen lock must bracket the wake probe exactly once."""
    events = re.findall(rb"^MID4X10-(screen-hold|awake|wake-result=\d+|screen-released)\r*$", log, re.M)
    require(events == [b"screen-hold", b"awake", b"wake-result=0", b"screen-released"],
            "incomplete discharge screen hold")


def check_preload_setting(log, *, stock):
    """Match the server's acknowledgement, never the serial command echo."""
    starts = list(re.finditer(rb"^I/boot_progress_pms_ready\( *(\d+)\): \d+\r*$", log, re.M))
    changes = list(re.finditer(rb"^(?:console:/ \$ )?I/ZygoteProcess *\( *(\d+)\): Changing app-zygote preload timeout "
                               rb"to (\d+) ms\.\r*$", log, re.M))
    child = re.search(rb"^I/Zygote *\( *\d+\): Process \d+ created for webview_zygote\r*$", log, re.M)
    require(len(starts) == 1 and child and starts[0].end() < child.start(),
            "missing preload observation interval")
    if stock:
        require(not changes and b"set-app-zygote-preload-timeout" not in log,
                "unexpected app-zygote timeout override")
    else:
        require(len(changes) == 1 and changes[0].groups() == (starts[0][1], b"90000") and
                starts[0].end() < changes[0].start() < child.start(),
                "missing system_server preload timeout confirmation before WebView")


def check_webview_warmup(log, server):
    """Observe one clean child through user unlock, not a rendered page or retry."""
    children = list(re.finditer(rb"^I/Zygote *\( *([1-9]\d*)\): Process \1 created for webview_zygote\r*$",
                                log, re.M))
    require(len(children) == 1 and children[0][1] != server, "expected one WebView child")
    child = children[0]
    prefix = rb"^I/WebViewZygoteInit *\( *" + child[1] + rb"\): "
    events = re.findall(prefix + rb"([^\r\n]+)\r*$", log[child.end():], re.M)
    require(events == [b"Starting WebViewZygoteInit",
                       b"Beginning application preload for com.android.webview",
                       b"Application preload done"], "incomplete WebView child warmup")
    require(not re.search(rb"^[WEF]/WebViewZygote(?:Init)? *\(", log, re.M),
            "WebView warmup reported an error or retry")
    done = re.search(prefix + rb"Application preload done\r*$", log, re.M)
    unlocked = secure_guest.user_unlock(log, server)
    require(unlocked and child.end() < done.start() < unlocked.start(),
            "missing same-server unlock after WebView warmup")


def check_lvds_renderer(log):
    """Do not count a recovered desktop after a fatal Android render failure."""
    require(not re.search(rb"^F/HWUI *\( *\d+\):|^F/libc *\( *\d+\): Fatal signal [^\n]*\(RenderThread\)",
                          log, re.M), "fatal HWUI or RenderThread failure in LVDS guest")
    require(not re.search(rb'avc:\s+denied[^\n]*comm="(?:hwuiTask\d+|RenderThread)" '
                          rb'name="(?:card\d+|renderD\d+)"', log), "HWUI DRM access denied")


def check_lvds_present(log):
    """Do not certify a focused desktop with rejected display 0 presents."""
    require(b"present failed for display 0:" not in log,
            "SurfaceFlinger rejected LVDS present")
    require(b"Prior frame still pending, skipping atomic commit" not in log
            and b"Composite failed for pipeline LVDS-1" not in log,
            "composer rejected LVDS present")
    require(b"Previously validated composition was not presented" not in log,
            "unpresented validated LVDS composition")


def _shade_timeout(log, begin, end, anr, pid, uid):
    """Require the virtual display's actual user-0 SystemUI window."""
    reason = (anr + rb"Input dispatching timed out \(([0-9a-f]{1,8}) NotificationShade is not responding\. "
              rb"Waited [1-9]\d*ms for FocusEvent\(hasFocus=true\)\)\.\r*\n")
    match = re.compile(reason, re.M).search(log, begin, end)
    if not match:
        return None
    window = (rb"^  Window #\d+ Window\{" + match[1] + rb" u0 NotificationShade\}:\r*\n"
              rb"    mDisplayId=0 mSession=Session\{[0-9a-f]+ " + pid + rb":u0a\d+\} [^\r\n]*\r*\n"
              rb"    mOwnerUid=" + uid + rb" [^\r\n]*\bpackage=com\.android\.systemui(?: |$)")
    if re.compile(window, re.M).search(log, begin, match.start()):
        return match
    return None


def _stack_before_wake(log, begin, end, server, pid):
    """Report order of console markers only, without dating the fault."""
    stack = (rb"^I/ActivityManager *\( *" + server + rb"\): Collecting stacks for pid "
             + pid + rb" into temporary file temp_anr_\d+\.txt\r*\n")
    stacks = list(re.compile(stack, re.M).finditer(log, begin, end))
    awake = list(re.compile(rb"^MID4X10-awake\r*\n", re.M).finditer(log, begin, end))
    return len(stacks) == len(awake) == 1 and stacks[0].end() <= awake[0].start()


def desktop_exit_report(log):
    """Match a complete death event to an earlier user 0 desktop start."""
    if b"I/am_proc_died" not in log:
        return None
    start = (rb"^I/am_proc_start\( *(\d+)\): \[0,([1-9]\d*),(\d+),"
             rb"(com\.android\.(?:systemui|launcher3)),")
    for event in re.finditer(start, log, re.M):
        server, pid, uid, package = event.groups()
        died = (rb"^I/am_proc_died\( *" + server + rb"\): \[0," + pid + b"," + re.escape(package)
                + rb",-?\d+,-?\d+\]\r*\n")
        death = re.compile(died, re.M).search(log, event.end())
        if death:
            # Only expose an allowlisted diagnosis. Do not copy arbitrary guest log data.
            tag = rb"^E/ActivityManager *\( *" + server + rb"\): "
            anr = (tag + rb"ANR in " + re.escape(package) + rb"\r*\n"
                   + tag + rb"PID: " + pid + rb"\r*\n"
                   + tag + rb"Reason: ")
            detail = package.decode("ascii")
            provider = anr + rb"ContentProvider not responding\r*\n"
            keyguard = (anr + rb"executing service com\.android\.systemui/\.keyguard\.KeyguardService,"
                        rb" waited [1-9]\d*ms\r*\n")
            bounds = (log, event.end(), death.start())
            report = re.compile(provider, re.M).search(*bounds)
            if report:
                detail += " after ContentProvider ANR"
            elif package == b"com.android.systemui":
                report = re.compile(keyguard, re.M).search(*bounds)
                if report:
                    detail += " after KeyguardService ANR"
                else:
                    report = _shade_timeout(*bounds, anr, pid, uid)
                    if report:
                        detail += " after NotificationShade focus ANR"
            if report and _stack_before_wake(log, event.end(), report.start(), server, pid):
                detail += " (stack collection before wake confirmation)"
            runtime = rb"^E/AndroidRuntime\( *" + pid + rb"\): "
            header = (runtime + rb"FATAL EXCEPTION: FinalizerWatchdogDaemon\r*\n"
                      + runtime + rb"Process: " + re.escape(package) + rb", PID: " + pid + rb"\r*\n"
                      + runtime + rb"java\.util\.concurrent\.TimeoutException: ")
            native_frames = (
                (b"android.content.res.ApkAssets", b"android.content.res.ApkAssets.nativeDestroy"),
                (b"android.content.res.AssetManager", b"android.content.res.AssetManager.nativeDestroy"),
                (b"android.util.PathParser$PathData", b"android.util.PathParser.nFinalize"),
            )
            for resource, method in native_frames:
                timeout = (header + re.escape(resource) + rb"\.finalize\(\) timed out after 10 seconds\r*\n"
                           + runtime + rb"[ \t]+at " + re.escape(method) + rb"\(Native Method\)\r*\n")
                if re.compile(timeout, re.M).search(log, event.end(), death.start()):
                    detail += " after " + resource.split(b".")[-1].decode("ascii") + " finalizer timeout"
                    break
            # SIGKILL alone does not distinguish memory pressure from framework action.
            parents = re.findall(rb"init: \.\.\. started service 'zygote' has pid ([1-9]\d*)\r*$",
                                 log[:event.start()], re.M)
            if len(parents) == 1:
                signal = (rb"^I/Zygote *\( *" + parents[0] + rb"\): Process " + pid
                          + rb" exited due to signal 9 \(Killed\)\r*\n")
                if re.compile(signal, re.M).search(*bounds):
                    detail += " (SIGKILL)"
            am = (rb"^I/am_kill *\( *" + server + rb"\): \[0," + pid + b"," + re.escape(package)
                  + rb",-?\d+,[^\r\n]+,-?\d+\]\r*\n")
            if re.compile(am, re.M).search(*bounds):
                detail += " with ActivityManager kill event"
            killers = re.findall(rb"init: \.\.\. started service 'lmkd' has pid ([1-9]\d*)\r*$",
                                 log[:event.start()], re.M)
            if len(killers) == 1:
                lmk = (rb"^I/lowmemorykiller *\( *" + killers[0] + rb"\): Kill '" + re.escape(package)
                       + rb"' \(" + pid + rb"\), uid " + uid + rb", oom_score_adj -?\d+ to free \d+kB rss,"
                       + rb" [^\r\n]+\r*\n")
                if re.compile(lmk, re.M).search(*bounds):
                    detail += " with lmkd kill event"
            return "desktop process exited during LVDS observation: " + detail
    return None


def desktop_process_lost(log):
    return desktop_exit_report(log) is not None


def slot_observed(log, *, h5_client, framework, health=False, usb=False, desktop=False, lvds=False, brightness=False):
    if any(marker in log for marker in (b"Failed to load kernel modules", b"Reboot failed -- System halted",
                                        b"Kernel panic", b"init: Service 'zygote' (pid ",
                                        b"init: Service 'surfaceflinger' (pid ", b"FATAL EXCEPTION IN SYSTEM PROCESS")):
        return True
    if b"started service 'surfaceflinger' has pid " not in log:
        return False
    if brightness:
        # Android logs the blocked threads between these two messages.
        # Let it finish the diagnostic before stopping the VM.
        if b"*** WATCHDOG KILLING SYSTEM PROCESS:" in log:
            return b"*** GOODBYE!" in log.rsplit(b"*** WATCHDOG KILLING SYSTEM PROCESS:", 1)[1]
        if lvds and desktop and desktop_process_lost(log):
            return True
        if not desktop:
            return re.search(rb"^MID4X10-brightness-end\r*$", log, re.M) is not None
        if re.search(rb"^MID4X10-display-timeout\r*\n", log, re.M):
            return True
    if lvds and not brightness:
        return re.search(rb"^MID4X10-panel-end\r*$", log, re.M) is not None
    if h5_client and b"Service 'vendor.mid4x10-vm-hci' (pid " not in log:
        return False
    if health and re.search(rb"^MID4X10-battery-error\r*\n", log, re.M):
        return True
    if usb and not re.search(rb"^MID4X10-usb=[^\r\n]*\r*\n", log, re.M):
        return False
    if desktop:
        return re.search(rb"^MID4X10-window-(?:end|error)\r*\n", log, re.M) is not None
    if health:
        return re.search(rb"^MID4X10-battery-(end|error)\r*\n", log, re.M) is not None
    if not framework:
        return True
    return (re.search(rb"^I/boot_progress_system_run\( *\d+\): \d+\r*\n", log, re.M) is not None
            and len(frames(log)) >= 2)


TLB_MARKER = b"MID4X10 QEMU kernel TLB range limit enabled"
RENDER_MARKER = b"MID4X10 QEMU Rockchip render node enabled"


def check_tlb_desktop(build):
    """The TLB comparison needs the same LVDS render driver as the desktop control."""
    import zlib

    root = build / "arch/arm/boot"
    image = root / "Image"
    if not image.is_file():
        return False  # Older prepackaged guests only provide zImage.
    raw = read_local(image, 64 << 20)
    if TLB_MARKER not in raw:
        return False
    require(RENDER_MARKER in raw, "missing Rockchip render node in TLB desktop kernel")
    compressed = read_local(root / "zImage", 32 << 20)
    offset = compressed.find(b"\x1f\x8b\x08")
    require(offset >= 0, "expected gzip TLB desktop kernel")
    stream = zlib.decompressobj(31)
    try:
        actual = stream.decompress(compressed[offset:], len(raw) + 1)
    except zlib.error as exc:
        raise ValueError("invalid compressed TLB desktop kernel") from exc
    require(stream.eof and actual == raw, "stale TLB desktop zImage")
    return True


def boot(tmp, build, work, card, path, r2, base, blob, *, radio=False, trace_rng=False, h5_client=False,
         framework=False, health=False, low_rate=False, usb=False, desktop=False, single_queue=False, dual=False,
         storage_trace=False, wakeup_stats=False, quad=False, loader_regs=None, shared=None,
         trust_nomap=False, dw_card=False, lvds=False, brightness=False, stock_preload=False, early_home=False,
         web_video=False, web_window=False, pmic_state=None, camera2=False, camera_jpeg=False, camera_repeat=False,
         camera_suite=False, camera_query=False, camera_paired=False, camera_window=False, camera_all=False):
    camera_suite = camera_suite or camera_all
    require(not camera_window or camera_repeat, "Camera2 window requires repeating preview")
    require(not camera_paired or (camera2 and not (camera_suite or camera_repeat or camera_jpeg)),
            "invalid paired Camera2 mode")
    require(not camera_query or camera_suite, "Camera2 query requires suite")
    require(not camera_suite or (camera2 and not camera_repeat and not camera_jpeg), "invalid Camera2 suite")
    require(not camera_repeat or (camera2 and not camera_jpeg), "repeating preview requires YUV Camera2")
    require(not camera_jpeg or camera2, "JPEG requires Camera2")
    require(not camera2 or (early_home and desktop and lvds and not web_video), "invalid Camera2 desktop")
    require(not web_window or web_video, "window sampling requires video")
    require((r2, base) == (0x65600000, 0x65bf0000), "unexpected RK monitor handoff")
    check_render = lvds and desktop and check_tlb_desktop(build)
    ram = tmp / "ram.gz"
    ram.write_bytes(blob)
    args = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True).strip()
    timeout = 2700 if desktop or brightness else 1800 if health else 720 if framework else 360
    video = None
    if camera2:
        from tee_camera import Camera
        video = Camera(jpeg=camera_jpeg, repeat=camera_repeat, suite=camera_suite,
                       query=camera_query, paired=camera_paired, window=camera_window, all_modes=camera_all)
    if web_video:
        from tee_webvideo import Video
        require(early_home and desktop and lvds, "web video needs the early DW desktop")
        video = Video(window=web_window)
        timeout = 4500
    normal, secure = secure_guest.boot(tmp, work, build / "arch/arm/boot/zImage", ram, args,
                                       card=card, timeout=timeout, rng=True, split_monitor=True, dual=dual, quad=quad,
                                       relocated_tree=path.read_bytes(), trace_rng=trace_rng, loader_regs=loader_regs,
                                       shared=shared, trust_nomap=trust_nomap, lvds=lvds,
                                       brightness=brightness, stock_preload=stock_preload, early_home=early_home,
                                       video=video, discharging=pmic_state == "discharge",
                                       framework=framework, health=health, low_rate=low_rate, usb=usb,
                                       desktop=desktop, single_queue=single_queue, storage_trace=storage_trace,
                                       wakeup_stats=wakeup_stats, skip_idle=lvds and desktop,
                                       receiver_grace=lvds and desktop and not (dual or quad),
                                       stop=lambda log: slot_observed(log, h5_client=h5_client, framework=framework,
                                                                      health=health, usb=usb, desktop=desktop, lvds=lvds,
                                                                      brightness=brightness))
    if lvds and desktop:
        failure = desktop_exit_report(normal)
        if failure:
            raise ValueError(failure)
        require(not RCU_STALL.search(normal), "RCU stall in LVDS desktop guest")
        if check_render:
            require(TLB_MARKER in normal and RENDER_MARKER in normal,
                    "missing TLB or Rockchip render marker at desktop boot")
    if camera2:
        video.verify(normal)
        print("PASS five Camera2 sessions including paired output and window samples" if camera_all else
              "PASS Camera2 repeating preview and two rendered window patterns" if camera_window else
              "PASS Camera2 paired YUV and JPEG from one capture" if camera_paired else
              "PASS Camera2 burst, JPEG and repeating preview in one boot" if camera_suite else
              "PASS Camera2 repeating preview and sequence completion" if camera_repeat else
              "PASS Camera2 front JPEG decoded by ImageReader" if camera_jpeg else
              "PASS Camera2 front preview through the framework and ImageReader")
    elif video:
        video.verify(normal)
        if web_window:
            print("PASS first and last VP9 window samples through PixelCopy")
        print("PASS local muted WebView VP9 playback with first and last Canvas samples")
    verify_slot_boot(normal, secure, h5_client=h5_client, usb=usb, dw_card=dw_card,
                     wakeup_stats=wakeup_stats)
    if shared is not None:
        shared.verify()
        print("PASS single OP-TEE startup across stock reset and Android slot")
    if dual or quad:
        check_dual_monitor(normal, secure, quad=quad)
        print("PASS", "four" if quad else "two", "CPUs online in the virtual OP-TEE SD slot")
    if single_queue:
        check_single_queue(normal)
        print("PASS one normal broadcast queue in both ActivityManager settings")
    if h5_client:
        from check_hci_vm import check_h5_client
        if desktop:
            from check_hci_vm import check_h5_android
            check_h5_android(normal)
            print("PASS Android Bluetooth ON with zero crashes after BOOT_COMPLETED on simulated H5")
        else:
            check_h5_client(normal)
        print("PASS Android Bluetooth Binder client, HCI Reset and ACL echo over simulated H5")
    if low_rate:
        check_animation(normal)
    if framework:
        elapsed = framework_start(normal)
        require(len(frames(normal)) >= 2, "missing distinct VKMS frames")
        print(f"PASS SD Zygote and system_server at {elapsed} ms, distinct VKMS frames")
    if health:
        from check_sd_health import verify_sd_health
        framework_start(normal, ams_ready=True)
        verify_sd_health(normal, pmic_state=pmic_state)
        if wakeup_stats:
            from check_sd_health import verify_wakeup_stats
            verify_wakeup_stats(normal, power_key=dw_card and lvds)
            print("PASS BatteryStats reported battery, ac and usb kernel wakeup sources")
        print("PASS simulated AXP192 through Health and Java BatteryService")
    if desktop:
        from tee_image import verify_boot_completed, verify_desktop
        if lvds:
            check_lvds_renderer(normal)
            check_preload_setting(normal, stock=stock_preload)
        if pmic_state == "discharge":
            check_screen_hold(normal)
        enabled = verify_boot_completed(normal, secure)
        if early_home:
            from tee_image import verify_early_home
            verify_early_home(normal)
            print("PASS focused LVDS Launcher3 before BOOT_COMPLETED finished")
        delay = verify_desktop(normal)
        if lvds:
            check_lvds_present(normal)
        if delay is not None:
            print("Launcher3 first frame delay (ms):", delay)
        print(f"PASS SD screen enabled at {enabled} ms, BOOT_COMPLETED and focused Launcher3")
    if radio:
        system_disk.verify_radio(normal)
        print("PASS first-stage RTL8723BS modules, NIC and VQ0 firmware and regulatory database lookup")
    print("PASS Android SD slot with virtual OP-TEE, KeyMint, vdc, APEX, Zygote and SurfaceFlinger")
    return normal


def verify_slot_boot(normal, secure, *, h5_client=False, usb=False, dw_card=False, wakeup_stats=False):
    secure_guest.check_sd_io(normal)
    verify(normal, secure)
    # Extended uid/threadtime logcat includes Chromium C++ warnings from
    # the post-desktop app. Keep kernel and interleaved warnings fatal.
    chromium = re.compile(rb"\d\d-\d\d \d\d:\d\d:\d\d\.\d{6} +[1-9]\d{4} +[1-9]\d* +[1-9]\d* "
                          rb"W chromium: \[WARNING:[a-zA-Z0-9_./-]+\.cc:\d+\] [^\r\n]+")
    warnings = []
    desktop_done = False
    for line in normal.splitlines():
        if line == b"MID4X10-window-end":
            desktop_done = True
        if b"WARNING:" not in line:
            continue
        if desktop_done and line.count(b"WARNING:") == 1 and chromium.fullmatch(line):
            continue
        warnings.append(line)
    if h5_client:
        vkms = normal.find(b"Loaded kernel module /lib/modules/vkms.ko")
        require(0 <= vkms < normal.find(b"init: Switching root") and
                normal.count(b"started service 'vendor.graphics.allocator' has pid ") == 1 and
                b"init: Service 'vendor.graphics.allocator' (pid " not in normal,
                "missing VKMS or unstable graphics allocator")
    if (h5_client or usb or wakeup_stats) and b"init: Compiling SELinux policy" in normal:
        # Guest secilc runs before Android generates the linker configuration.
        early = (b'init: /system/bin/secilc: WARNING: linker: Warning: failed to find generated '
                 b'linker configuration from "/linkerconfig/ld.config.txt"')
        if len(warnings) == 1 and warnings[0].endswith(early) and warnings[0].count(b"WARNING:") == 1:
            warnings.clear()
    require(b"DT missing boot CPU" not in normal and not warnings,
            "unexpected board initialization warning")
    if dw_card:
        from qemu_early import check_dw_card
        check_dw_card(normal)
    # QEMU chooses a new SD relative card address (RCA) on reset.
    cards = re.findall(rb"mmcblk0: mmc0:([0-9a-f]{4}) QEMU! 4\.00 GiB", normal)
    require(len(cards) == 1, "expected one virtual SD card")
    events = (b"Machine model: Polaroid MIDB147PCE51.112 microSD test",
              b"Load bootconfig: 102 bytes 5 nodes",
              b"optee: initialized driver",
              (b"init: Boot device 10214000.mmc/mmc_host/mmc0/mmc0:" if dw_card else
               b"init: Boot device 3f000000.pcie/pci0000:00/0000:00:01.0/mmc_host/mmc0/mmc0:")
              + cards[0] + b" found via partition UUID",
              b"EXT4-fs (mmcblk0p4): mounted filesystem",
              b"EXT4-fs (mmcblk0p2): mounted filesystem",
              b"init: init second stage started!",
              b"__mount(source=/dev/block/by-name/mid4x10-data,target=/data,type=ext4)=0: Success",
              b"/system/bin/vdc keymaster earlyBootEnded)' (pid ",
              b"started service 'surfaceflinger' has pid ")
    position = 0
    for event in events:
        index = normal.find(event, position)
        require(index >= 0, "missing or out-of-order SD boot event " + event.decode())
        position = index + len(event)
