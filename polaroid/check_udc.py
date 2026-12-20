"""Static RK3126 Android UDC preflight. Does not detect a connected cable or run a guest."""
from pathlib import Path
import argparse
import subprocess
import tempfile

from check_boot_memory import check_build
from check_stock import require
from check_radio import cells

USB = "/usb@10180000"
PHY = "/syscon@20008000/usb2phy@17c"
PORT = PHY + "/otg-port"
CRU = "/clock-controller@20000000"
GIC = "/interrupt-controller@10139000"
REQUIRED = """SYSFS OF OF_ADDRESS OF_IRQ ARM_GIC MFD_SYSCON REGMAP_MMIO REGULATOR
    ROCKCHIP_GRF CLK_RK312X COMMON_CLK_ROCKCHIP EXTCON GENERIC_PHY PHY_ROCKCHIP_INNO_USB2
    USB_DWC2 USB_DWC2_PERIPHERAL USB_GADGET USB_LIBCOMPOSITE CONFIGFS_FS
    USB_CONFIGFS USB_CONFIGFS_F_FS USB_F_FS AIO""".split()


def settings(text):
    lines = set(text.splitlines())
    for name in REQUIRED:
        require(f"CONFIG_{name}=y" in lines, f"need built-in {name}")
    require(not any(line.startswith("CONFIG_USB_G_SERIAL=") for line in lines),
            "legacy serial gadget would compete for the UDC")
    require("CONFIG_USB_DUMMY_HCD=y" not in lines, "unexpected built-in dummy UDC")


def tree(dt, stock):
    def string(node, key):
        return subprocess.check_output(["fdtget", "-ts", dt, node, key], text=True).strip()

    def check(node, key, expected):
        value = string(node, key) if isinstance(expected, str) else cells(dt, node, key)
        require(value == expected, f"unexpected {node}/{key}")

    check("/", "compatible", "polaroid,midb147pce51 rockchip,rk3126")
    check("/", "interrupt-parent", cells(dt, GIC, "phandle"))
    check(GIC, "compatible", "arm,cortex-a7-gic")
    check(CRU, "compatible", "rockchip,rk3128-cru")
    check(CRU, "clocks", cells(dt, "/oscillator", "phandle"))
    check("/oscillator", "clock-frequency", (24000000,))
    check("/syscon@20008000", "compatible", "rockchip,rk3128-grf syscon simple-mfd")
    check("/syscon@20008000", "reg", (0x20008000, 0x1000))
    for node in (USB, PHY, PORT, "/syscon@20008000"):
        props = subprocess.check_output(["fdtget", "-p", dt, node], text=True).split()
        require(not {"interrupts-extended", "interrupt-parent"}.intersection(props),
                "unexpected IRQ override on " + node)
    for node in (USB, PHY, PORT):
        check(node, "status", "okay")
    for node in ("/usb@101c0000", "/usb@101e0000"):
        check(node, "status", "disabled")
    for node in (GIC, CRU, "/syscon@20008000", "/oscillator"):
        keys = subprocess.check_output(["fdtget", "-p", dt, node], text=True).split()
        if "status" in keys:
            check(node, "status", "okay")
    keys = subprocess.check_output(["fdtget", "-p", dt, USB], text=True).split()
    require("mask" not in keys, "masked OF device name")
    check(USB, "compatible", "rockchip,rk3128-usb rockchip,rk3066-usb snps,dwc2")
    check(USB, "dr_mode", "peripheral")
    check(USB, "reg", (0x10180000, 0x40000))
    check(USB, "interrupts", (0, 10, 4))
    check(USB, "reg", cells(stock, USB, "reg"))
    check(USB, "interrupts", cells(stock, USB, "interrupts"))
    check(USB, "phy-names", "usb2-phy")
    check(USB, "phys", cells(dt, PORT, "phandle"))
    check(USB, "clock-names", "otg")
    cru, = cells(dt, CRU, "phandle")
    check(USB, "clocks", (cru, 474))  # HCLK_OTG
    check(PHY, "compatible", "rockchip,rk3128-usb2phy")
    check(PHY, "reg", (0x17c, 12))
    check(PHY, "clock-names", "phyclk")
    check(PHY, "clocks", (cru, 142))  # SCLK_OTGPHY0
    check(PHY, "clock-output-names", "usb480m_phy")
    check(PHY, "assigned-clocks", (cru, 154))  # SCLK_USB480M
    check(PHY, "assigned-clock-parents", cells(dt, PHY, "phandle"))
    check(PORT, "#phy-cells", (0,))
    check(PORT, "interrupt-names", "otg-bvalid otg-id linestate")
    check(PORT, "interrupts", (0, 35, 4, 0, 51, 4, 0, 52, 4))
    require(cells(stock, "/dwc-control-usb@20008000", "interrupts") == (0, 35, 4),
            "stock BVALID mismatch")
    return f"{cells(dt, USB, 'reg')[0]:x}.{USB[1:].split('@')[0]}"


def contexts(name, text):
    path = f"/devices/platform/{name}/udc/{name}/state"
    rows = [line.split() for line in text.splitlines() if line.startswith("genfscon sysfs ")
            and "/udc/" in line and "u:object_r:sysfs_udc:s0" in line]
    require(rows == [["genfscon", "sysfs", path, "u:object_r:sysfs_udc:s0"]],
            "unexpected board UDC label")
    return path


def kernel(build):
    settings((build / ".config").read_text())
    check_build(build)
    elf = build / "vmlinux"
    with tempfile.TemporaryDirectory() as work:
        flat = Path(work) / "Image"
        subprocess.run(["llvm-objcopy", "-O", "binary", "-R", ".comment", "-S", elf, flat], check=True)
        require(flat.read_bytes() == (build / "arch/arm/boot/Image").read_bytes(),
                "vmlinux does not match ARM Image")
    nm = subprocess.check_output(["llvm-nm", "-n", elf], text=True)
    symbols = {row[2]: int(row[0], 16) for line in nm.splitlines() if len(row := line.split()) == 3}
    for key in ("rk3128_clk_init", "platform_bus", "of_device_make_bus_id", "udc_class",
                "rk3128_usb2phy_tuning", "rockchip_usb2phy_probe", "rockchip_usb2phy_port_irq_init",
                "dwc2_driver_probe", "dwc2_set_rk_params", "dwc2_gadget_init", "usb_add_gadget_udc",
                "usb_gadget_set_state", "configfs_composite_bind", "ffs_func_bind"):
        require(key in symbols, f"missing kernel symbol {key}")
    require("gserial_init" not in symbols, "legacy serial gadget linked")
    initcalls = []
    for suffix in ("of_platform_default_populate_init3s", "usb_udc_init4",
                   "rockchip_usb2phy_driver_init6", "dwc2_platform_driver_init6"):
        matches = [v for k, v in symbols.items() if k.startswith("__initcall") and k.endswith(suffix)]
        require(len(matches) == 1, f"missing or ambiguous initcall {suffix}")
        initcalls.append(matches[0])
    require(all(a < b for a, b in zip(initcalls, initcalls[1:])), "unexpected initcall order")
    return symbols


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("build", "dtb", "stock", "contexts"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    kernel(args.build)
    name = tree(args.dtb, args.stock)
    print("Predicted state path:", "/sys" + contexts(name, args.contexts.read_text()))
    print("PASS built-in DWC2, PHY, IRQs, clocks, initcall order and label. Physical probe untested.")
