"""Opt-in RK3126 LCD path for the guarded single-bank SD experiment."""
import re
import subprocess

from check_radio import cells
from check_stock import require


VOP = "/vop@1010e000"
MMU = "/iommu@1010e300"
PHY = "/phy@20038000"
PWM = "/pwm@20050000"
OUTPUTS = (VOP, MMU, PHY, PWM, "/display-subsystem", "/lvds", "/panel",
           "/regulator-panel", "/backlight")


def text(path, node, key):
    return subprocess.check_output(["fdtget", "-ts", path, node, key], text=True).strip()


def check_panel(path, *, active=True):
    def handle(node):
        value, = cells(path, node, "phandle")
        require(0 < value < 0xffffffff, "invalid panel phandle")
        return value

    for node in OUTPUTS:
        require(text(path, node, "status") == ("okay" if active else "disabled"),
                f"unexpected LCD state at {node}")
    for node in ("/gpu@10090000", "/hdmi@20034000", "/dsi@10110000",
                 "/video-codec@10106000", "/iommu@10106800"):
        require(text(path, node, "status") == "disabled", f"unexpected active device {node}")
    for name, base, size in (("boot-logo", 0x9dc00000, 0x2000000), ("optee", 0x68400000, 0x1000000)):
        node = f"/reserved-memory/{name}@{base:x}"
        require(cells(path, node, "reg") == (base, size) and cells(path, node, "no-map") == (),
                f"missing {name} reservation")

    for node, key, target in (("/display-subsystem", "ports", VOP + "/port"),
                              (VOP, "iommus", MMU), ("/lvds", "phys", PHY),
                              ("/panel", "power-supply", "/regulator-panel"),
                              ("/panel", "backlight", "/backlight"),
                              (PWM, "pinctrl-0", "/pinctrl/pwm0/pwm0-pin")):
        require(cells(path, node, key) == (handle(target),), f"wrong LCD link {node} {key}")
    for a, b in ((VOP + "/port/endpoint@2", "/lvds/ports/port@0/endpoint"),
                 ("/lvds/ports/port@1/endpoint", "/panel/port/endpoint")):
        require(cells(path, a, "remote-endpoint") == (handle(b),) and
                cells(path, b, "remote-endpoint") == (handle(a),), "broken LVDS graph")

    domain = handle("/syscon@100a0000/power-controller"), 1
    for node in (VOP, MMU, PHY, "/lvds"):
        require(cells(path, node, "power-domains") == domain, "missing VIO domain")
    cru = handle("/clock-controller@20000000")
    require(text(path, PHY, "clock-names") == "ref pclk pclk_host h2p" and
            cells(path, PHY, "clocks") == (cru, 148, cru, 370, cru, 325, cru, 469) and
            cells(path, PHY, "resets") == (cru, 36), "unexpected LVDS bus clocks or reset")
    require(cells(path, "/regulator-panel", "gpio") == (handle("/pinctrl/gpio@2007c000"), 27, 1)
            and b"enable-active-high" not in subprocess.check_output(
                ["fdtget", "-p", path, "/regulator-panel"]).split()
            and cells(path, "/regulator-panel", "startup-delay-us") == (10000,),
            "unexpected LCD supply")
    require(cells(path, "/backlight", "pwms") == (handle(PWM), 0, 25000, 0)
            and cells(path, "/backlight", "brightness-levels") == (0, 255)
            and cells(path, "/backlight", "num-interpolated-steps") == (255,)
            and cells(path, "/backlight", "default-brightness-level") == (128,)
            and cells(path, "/pinctrl/pwm0/pwm0-pin", "rockchip,pins")[:3] == (0, 26, 1),
            "unexpected backlight wiring")
    require(text(path, "/panel", "data-mapping") == "jeida-18" and
            b"data-mirror" not in subprocess.check_output(["fdtget", "-p", path, "/panel"]).split(),
            "unexpected LVDS data mapping")
    # Keep sync widths and both porches, even when the totals are unchanged.
    timing = {"clock-frequency": 39600000,
              "hactive": 1024, "hfront-porch": 18, "hsync-len": 10, "hback-porch": 100,
              "vactive": 600, "vfront-porch": 6, "vsync-len": 2, "vback-porch": 8,
              "hsync-active": 0, "vsync-active": 0, "de-active": 0, "pixelclk-active": 0}
    for key, value in timing.items():
        require(cells(path, "/panel/panel-timing", key) == (value,), f"unexpected panel mode {key}")
    flags = subprocess.check_output(["fdtget", "-p", path, "/panel/panel-timing"]).split()
    require(not {b"interlaced", b"doublescan", b"doubleclk"}.intersection(flags),
            "unexpected panel scan flags")


def enable_panel(path, build):
    config = set((build / ".config").read_text().splitlines())
    for name in ("DRM_ROCKCHIP", "ROCKCHIP_VOP", "ROCKCHIP_LVDS", "DRM_PANEL_LVDS",
                 "ROCKCHIP_IOMMU", "PHY_ROCKCHIP_INNO_DSIDPHY", "ROCKCHIP_PM_DOMAINS",
                 "PWM_ROCKCHIP", "BACKLIGHT_PWM", "REGULATOR_FIXED_VOLTAGE"):
        require(f"CONFIG_{name}=y" in config, f"missing built-in {name}")
    require(b"failed to get host pclk" in (build / "arch/arm/boot/Image").read_bytes(),
            "rebuild with the Polaroid PHY power patch")
    check_panel(path, active=False)
    for node in OUTPUTS:
        subprocess.run(["fdtput", "-ts", path, node, "status", "okay"], check=True)
    check_panel(path)


def check_drm(log):
    for message in (b"2007c000.gpio: probed", b"1010e000.vop: Adding to iommu group",
                    b"rockchip-drm display-subsystem: bound 1010e000.vop ",
                    b"rockchip-drm display-subsystem: bound lvds ",
                    b"[drm] Initialized rockchip 1.0.0 for display-subsystem on minor 0"):
        require(message in log, "missing " + message.decode())
    for message in (b"Failed to attached device 1010e000.vop", b"1010e300.iommu: Error",
                    b"request timed out", b"FORCE_RESET command timed out",
                    b"Unable to handle kernel", b"Division by zero in kernel", b"Kernel panic"):
        require(message not in log, "guest error: " + message.decode())


def check_android_panel(log, *, backlight=False):
    """Distinguish a real HWC assignment from a process start or headless display."""
    from check_graphics_boot import check_services

    # The kernel can print a cgroup event between a complete HWC
    # association and its CRLF. Require both terminators and keep the event.
    if backlight:
        log = re.sub(rb"^(I/drmhwc *\( *\d+\): Associated backlight backlight with display 0)"
                     rb"(\[ *\d+\.\d{6}\] libprocessgroup: Created cgroup /sys/fs/cgroup/system/"
                     rb"uid_\d+/pid_\d+)\r\n\r\n", rb"\1\n\2\n", log, flags=re.M)
    log = log.replace(b"\r", b"")
    policy = log.find(b"init: Loading SELinux policy")
    require(log.count(b"Kernel command line:") == 1 and policy > 0 and
            b"Initialized vkms " not in log and b"vkms.ko" not in log, "expected one non-VKMS boot")
    check_drm(log[:policy])
    checkpoint = check_services(log, policy, require_composer=True)
    require(not any(marker in log for marker in (b"DRM/KMS master access required", b"EGL_NOT_INITIALIZED",
                                                b"Can't find service: SurfaceFlinger", b"Kernel panic")),
            "graphics initialization failed")
    require(b"headless mode" not in log and b"vblank wait timed out" not in log,
            "fallback display or missing frame interrupt")
    start = list(re.finditer(rb"^MID4X10-panel-start\n", log, re.M))
    end = list(re.finditer(rb"^MID4X10-panel-end$", log, re.M))
    require(len(start) == len(end) == 1 and policy < start[0].start() < end[0].start(),
            "incomplete LVDS console result")
    report = log[start[0].end():end[0].start()]
    require(re.search(rb"^/sys/class/drm/card0-LVDS-1$", report, re.M), "missing LVDS connector")
    pid = re.search(rb"init: \.\.\. started service 'vendor\.hwcomposer-3' has pid (\d+)", log)[1]
    attach = (rb"^I/drmhwc *\( *" + pid +
              rb"\): Attaching pipeline 'LVDS-1' to the display #0 \(Primary\)$")
    pipeline = re.compile(attach, re.M).search(log, checkpoint, end[0].start())
    require(pipeline, "composer did not attach LVDS")
    dump = log[pipeline.end():end[0].start()]
    ids = re.findall(rb"^Display (\d+) \(HWC display 0\):", dump, re.M)
    require(len(ids) == 1 and re.findall(rb"^Display (\d+)$", dump, re.M) == ids,
            "expected one matching primary display")
    display = dump.split(b"\nDisplay " + ids[0] + b"\n", 1)[-1]
    require(b"    connectionType=Internal\n" in display and b"    powerMode=On\n" in display and
            re.search(rb"^ +activeMode=[^\n]*resolution=1024x600, vsyncRate=55\.80 Hz,", display, re.M),
            "SurfaceFlinger did not report the active native mode")
    if backlight:
        prefix = rb"^I/drmhwc *\( *" + pid + rb"\): "
        info = re.search(prefix + rb"Backlight /sys/class/backlight/backlight/ "
                         rb"\(powered=(?:yes|no) max=255 hw encoding\)$", dump, re.M)
        linked = re.search(prefix + rb"Associated backlight backlight with display 0$", dump, re.M)
        require(info and linked and info.end() < linked.start() < dump.index(b"\nDisplay "),
                "missing PWM backlight association")
        require(not re.search(rb'avc:\s+denied[^\n]*name="(?:brightness|bl_power|max_brightness|scale)"'
                              rb'[^\n]*scontext=u:r:hal_graphics_composer_default:', log) and
                not re.search(rb"permissive=1|enforcing=0|selinux=permissive", log),
                "backlight denial or permissive policy")
