"""Diskless test of the actual AXP192 MFD and board monitor on an emulated I2C bus."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .build import archive
    from .smoke import run_guest
else:
    from build import archive
    from smoke import run_guest


def payload(tmp, modules, snapshot=False, *, camera=False):
    init = tmp / "init"
    flags = ["-DPMIC_CAMERA_TEST"] if camera else []
    subprocess.run(["clang", "--target=armv7a-linux-gnueabi", "-marm", "-DPMIC_BUS_TEST", *flags,
                    "-mfloat-abi=soft", "-ffreestanding", "-fno-stack-protector", "-fno-pie",
                    "-nostdlib", "-static", "-fuse-ld=lld", "-Oz", "-Wall", "-Wextra", "-Werror",
                    Path(__file__).with_name("init.c"), "-o", init], check=True)
    extra = [("sys", 0o40555, b"")]
    drivers = ("mid4x10_snapshot.ko",) if snapshot else ("mid4x10_power.ko", "mid4x10_gpio.ko")
    if camera:
        drivers += ("mid4x10_camera_gpio.ko",)
    for name in ("mid4x10_bus_test.ko", *drivers):
        extra.append((name, 0o100400, (modules / name).read_bytes()))
    return archive(init.read_bytes(), extra)


def tree(tmp, irq, ready, *, snapshot=False, fail_state=False, camera=None):
    dtb = tmp / "pmic.dtb"
    subprocess.run(["qemu-system-arm", "-cpu", "cortex-a7", "-m", "1024", "-nodefaults",
                    "-nographic", "-M", f"virt,dumpdtb={dtb}"], check=True, timeout=10)
    bus = "/mid4x10-test-bus"
    pmic = bus + "/pmic@34"
    monitor = "/power-monitor"
    subprocess.run(["fdtput", "-cp", dtb, pmic, monitor], check=True)

    def put(name, key, kind, *args):
        subprocess.run(["fdtput", "-t", kind, dtb, name, key, *args], check=True)

    put(bus, "#address-cells", "u", "1")
    put(bus, "#size-cells", "u", "0")
    put(pmic, "reg", "x", "34")
    if ready:
        put(bus, "test-open-drain", "u")
    if camera is not None:
        put(bus, "test-camera", "u")
        if camera == "input":
            put(bus, "test-camera-input", "u")
    if snapshot:
        put(bus, "test-snapshot", "u")
        if fail_state:
            put(bus, "test-fail-state", "u")
        put(pmic, "compatible", "s", "polaroid,mid4x10-axp192-snapshot")
        return dtb
    put(pmic, "compatible", "s", "x-powers,axp192")
    put(pmic, "phandle", "x", "10000")
    if irq:
        put(pmic, "interrupts", "u", "0", "120", "4")
    put(monitor, "compatible", "s", "polaroid,mid4x10-power")
    put(monitor, "pmic", "x", "10000")
    radio = "/radio-gpio"
    subprocess.run(["fdtput", "-cp", dtb, radio], check=True)
    put(radio, "compatible", "s", "polaroid,mid4x10-radio-gpio")
    put(radio, "pmic", "x", "10000")
    put(radio, "gpio-controller", "u")
    put(radio, "#gpio-cells", "u", "2")
    # fdtput prepends nodes. Request WLAN low first, then BT high.
    for offset, level in ((1, "high"), (0, "low")):
        node = f"{radio}/hog-{offset}"
        subprocess.run(["fdtput", "-c", dtb, node], check=True)
        put(node, "gpio-hog", "u")
        put(node, "gpios", "u", str(offset), "0")
        put(node, "output-" + level, "u")
    if camera is not None:
        controller = "/camera-gpio"
        node = controller + "/hog"
        subprocess.run(["fdtput", "-cp", dtb, node], check=True)
        put(controller, "compatible", "s", "polaroid,mid4x10-camera-gpio")
        put(controller, "pmic", "x", "10000")
        put(controller, "gpio-controller", "u")
        put(controller, "#gpio-cells", "u", "2")
        put(node, "gpio-hog", "u")
        put(node, "gpios", "u", "1" if camera == "rear" else "0", "0")
        put(node, "output-low", "u")
    return dtb


def verify(log, irq, ready, *, camera=None):
    if any(key in log for key in (b"WARNING:", b"BUG:", b"Kernel panic", b"invalid transfer")):
        raise ValueError("kernel or bus error")
    markers = (b"AXP20x variant AXP192 found", b"AXP20X driver loaded", b"\n4127200\n",
               b"\n434000\n", b"MID4X10 PMIC ADC disabled ENODATA", b"MID4X10 PMIC poweroff",
               b"reboot: Power down")
    if any(log.count(key) != 1 for key in markers):
        raise ValueError("missing or duplicate MFD, battery, ADC or poweroff evidence")
    positions = [log.index(key) for key in markers]
    if positions != sorted(positions):
        raise ValueError("unexpected PMIC event order")
    writes = list(re.finditer(rb"MID4X10 PMIC write ([0-9a-f]{2}=[0-9a-f]{2})$", log, re.M))
    expected = b"40=01 44=fe 41=00 45=ff 42=04 46=fb 43=02 47=fd 4a=78 4d=87".split() if irq else []
    radio = [b"96=0c", b"96=0e"] if ready else []
    outputs = {None: [], "input": [], "front": [b"94=75"], "rear": [b"94=73"]}[camera]
    if log.count(b"AXP192 camera lines unavailable") != int(camera == "input"):
        raise ValueError("unexpected camera GPIO probe result")
    if (log.count(b"MID4X10 PMIC write") != len(writes)
            or [w[1] for w in writes] != expected + radio + outputs + [b"32=93"]
            or any(not positions[0] < w.start() < positions[1] for w in writes[:len(expected)])
            or writes[-1].start() < positions[-1]):
        raise ValueError("unexpected probe, monitor or shutdown write")
    events = re.findall(rb"MID4X10 PMIC (mode .*|write .*)$", log[positions[1]:positions[-1]], re.M)
    sequence = ([b"mode 85", b"mode 85", b"write 96=0c", b"mode 85", b"write 96=0e"]
                if ready else [b"mode 00"])
    sequence.extend(b"write " + value for value in outputs)
    if events != sequence or log.count(b"AXP192 radio outputs unavailable") != int(not ready):
        raise ValueError("unexpected radio mode check or GPIO sequence")


def verify_snapshot_bus(log, ready, fail_state, *, camera=False):
    if any(key in log for key in (b"WARNING:", b"BUG:", b"Kernel panic", b"invalid transfer",
                                  b"AXP20x variant", b"AXP20X driver loaded", b"MID4X10 PMIC write")):
        raise ValueError("unexpected kernel error, MFD probe or register write")
    reads = re.findall(rb"MID4X10 snapshot read (.*)$", log, re.M)
    registers = [b"92", b"93", b"94"] if camera else [b"95", b"96"]
    if reads != [reg + b" len 1" for reg in registers]:
        raise ValueError("unexpected snapshot reads")
    mode = b"85" if ready else b"00"
    sample = (b"REG92=f8 REG93=" + (b"a0" if ready else b"a1") + b" REG94=77"
              if camera else b"REG95=" + mode + b" REG96=0d")
    expected = [] if fail_state else [sample]
    if (re.findall(rb"AXP192 snapshot (.*)$", log, re.M) != expected
            or log.count(b"AXP192 state read failed") != int(fail_state)):
        raise ValueError("unexpected snapshot result")
    return b"unavailable" if fail_state else expected[0]


def verify_snapshot(log, ready, fail_state):
    report = verify_snapshot_bus(log, ready, fail_state)
    if fail_state:
        # ttyAMA0 can emit pending printk lines between PID 1's last
        # character and its newline. Only accept the complete failed
        # probe block, including the displaced newline. Keep all records.
        stamp = rb"\[ *[0-9]+\.[0-9]{6}\] "
        records = (rb"MID4X10 snapshot read 95 len 1", rb"MID4X10 PMIC mode " + (b"85" if ready else b"00"),
                   rb"MID4X10 snapshot read 96 len 1",
                   rb"mid4x10-snapshot 0-0034: error -121: AXP192 state read failed",
                   rb"mid4x10-snapshot 0-0034: probe with driver mid4x10-snapshot failed with error -121")
        block = b"".join(stamp + line + rb"\n" for line in records)
        log = re.sub(rb"^(MIDB147PCE51: AXP192 unavailable)(" + block + rb")\n", rb"\1\n\2", log, flags=re.M)
    if re.findall(rb"MIDB147PCE51: AXP192 (.*)$", log, re.M) != [report, report]:
        raise ValueError("unexpected cached snapshot reports")
    if log.count(b"MID4X10 snapshot poweroff") != 1 or log.count(b"reboot: Power down") != 1:
        raise ValueError("unexpected snapshot shutdown")


def run(kernel, modules, *, camera=False):
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        image = payload(tmp, modules, snapshot=True)
        for ready, fail in ((False, False), (True, False), (True, True)):
            dtb = tree(tmp, False, ready, snapshot=True, fail_state=fail)
            log = run_guest(kernel, image, 1024, dtb=dtb)
            verify_snapshot(log, ready, fail)
            print(f"PASS snapshot open-drain={ready}, state failure={fail}, zero register writes")
        image = payload(tmp, modules)
        for irq in (False, True):
            for ready in (False, True):
                log = run_guest(kernel, image, 1024, dtb=tree(tmp, irq, ready))
                verify(log, irq, ready)
                print(f"PASS AXP192 IRQ={irq}, {10 if irq else 0} probe writes, "
                      f"{2 if ready else 0} radio writes, ADC loss detected, one shutdown write")

        if camera:
            image = payload(tmp, modules, camera=True)
            for mode in ("front", "rear", "input"):
                dtb = tree(tmp, True, True, camera=mode)
                log = run_guest(kernel, image, 1024, dtb=dtb)
                verify(log, True, True, camera=mode)
                print(f"PASS AXP192 camera={mode}, radio, ADC loss and shutdown")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("modules", type=Path)
    parser.add_argument("--camera", action="store_true", help="also load the camera GPIO provider")
    args = parser.parse_args()
    run(args.kernel, args.modules, camera=args.camera)
