"""Check the direct root MMIO map and RK312x microSD host in the Linux DTB."""
import argparse
from pathlib import Path
import subprocess

from check_radio import cells
from check_stock import BOOT, read_local, require


SD = "/mmc@10214000"
SDIO = "/mmc@10218000"


def check_map(nodes, rows):
    # Three adjacent 16 KiB hosts. A unit address in a node name does not set reg.
    expected = {SD: (0x10214000, 0x4000), SDIO: (0x10218000, 0x4000)}
    require(expected.keys() <= set(nodes), "missing SD or SDIO host")
    for node, row in zip(nodes, rows, strict=True):
        reg = tuple(map(int, row.split()))
        if node in expected:
            require(reg == expected[node], "wrong SD or SDIO register range")
            continue
        require(len(reg) % 2 == 0, "invalid root register range")
        for start, size in zip(reg[::2], reg[1::2]):
            require(start >= 0x10220000 or start + size <= 0x10214000,
                    "unexpected root register overlap with SD, SDIO or eMMC")


def check_pinmux(tree):
    # GPIO1_C2/C3 also carry UART2. Validate the selected function,
    # even when the UART controller itself is disabled.
    groups = {"clk": (16,), "cmd": (15,), "det": (17,), "bus4": (18, 19, 20, 21)}
    selected = cells(tree, SD, "pinctrl-0")
    names = subprocess.check_output(["fdtget", "-ts", tree, SD, "pinctrl-names"]).split()
    require(names == [b"default"] and len(selected) == len(set(selected)) == len(groups)
            and cells(tree, SD, "bus-width") == (4,), "unexpected SD pin configuration")
    default, = cells(tree, "/pinctrl/pcfg-pull-default", "phandle")
    none, = cells(tree, "/pinctrl/pcfg-pull-none", "phandle")
    for group, bias in (("default", b"bias-pull-pin-default"), ("none", b"bias-disable")):
        path = "/pinctrl/pcfg-pull-" + group
        props = subprocess.check_output(["fdtget", "-p", tree, path]).split()
        require([p for p in props if p.startswith(b"bias-")] == [bias], "unexpected SD pin bias")
    for handle, (name, numbers) in zip(selected, groups.items(), strict=True):
        group = "/pinctrl/sdmmc/sdmmc-" + name
        require(cells(tree, group, "phandle") == (handle,), "wrong SD pin group")
        pins = cells(tree, group, "rockchip,pins")
        require(len(pins) == 4 * len(numbers) and
                all(pins[4 * i:4 * i + 4] == (1, pin, 1, none if name == "clk" else default) for i, pin in enumerate(numbers)),
                "unexpected SD pin or mux function")


def check_console(tree):
    props = subprocess.check_output(["fdtget", "-p", tree, "/chosen"]).split()
    args = subprocess.check_output(["fdtget", "-ts", tree, "/chosen", "bootargs"]).split()
    require(not {b"stdout-path", b"linux,stdout-path"} & set(props) and
            [word for word in args if word.split(b"=", 1)[0] in
             (b"console", b"earlycon", b"earlyprintk")] == [b"console=ttyGS0"],
            "unexpected board console")


def uses_cd_gpio(tree):
    return b"cd-gpios" in subprocess.check_output(["fdtget", "-p", tree, SD]).split()


def check_routing(tree, *, require_cd_gpio=False):
    def get(*args):
        return subprocess.check_output(["fdtget", *args], text=True)

    require(cells(tree, "/", "#address-cells") == cells(tree, "/", "#size-cells") == (1,),
            "expected one-cell root addresses and sizes")
    nodes = ["/" + name for name in get("-l", tree, "/").split()]
    pairs = [item for node in nodes for item in (node, "reg")]
    check_map(nodes, get("-tu", "-d", "", tree, *pairs).splitlines())
    require(get(tree, SD, "status").strip() == "okay"
            and get(tree, SDIO, "status").strip() == "disabled"
            and get(tree, "/serial@20068000", "status").strip() == "disabled"
            and "rockchip,rk3288-dw-mshc" in get(tree, SD, "compatible").split(),
            "expected SD-only routing and matching Rockchip driver")
    check_pinmux(tree)
    props = set(get("-p", tree, SD).split())
    require({"no-mmc", "no-sdio", "no-1-8-v"} <= props and not {"no-sd", "non-removable"} & props,
            "expected removable SD-only host")
    require(not {"broken-cd", "cd-inverted", "cd-gpio", "vmmc-supply", "vqmmc-supply"} & props,
            "unexpected SD detection or supply override")
    # Earlier SD images used native detect. New builds use the factory GPIO.
    if require_cd_gpio or {"cd-gpios", "cd-debounce-delay-ms"} & props:
        bank = "/pinctrl/gpio@20084000"
        require({"cd-gpios", "cd-debounce-delay-ms"} <= props and
                cells(tree, bank, "reg") == (0x20084000, 0x100) and
                cells(tree, SD, "cd-gpios") == (*cells(tree, bank, "phandle"), 3, 1) and
                cells(tree, SD, "cd-debounce-delay-ms") == (200,), "unexpected SD detect GPIO")
    # rk3128-cru.h: HCLK_SDMMC, SCLK_SDMMC, drive, sample and SRST_SDMMC.
    cru, = cells(tree, "/clock-controller@20000000", "phandle")
    dma, = cells(tree, "/dma-controller@20078000", "phandle")
    require(get(tree, SD, "clock-names").split() == ["biu", "ciu", "ciu-drive", "ciu-sample"]
            and cells(tree, SD, "clocks") == (cru, 456, cru, 68, cru, 114, cru, 118)
            and get(tree, SD, "reset-names").strip() == "reset"
            and get(tree, SD, "dma-names").strip() == "rx-tx"
            and cells(tree, SD, "resets") == (cru, 81)
            and cells(tree, SD, "dmas") == (dma, 10)
            and cells(tree, SD, "interrupts") == (0, 14, 4), "unexpected SD host resources")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-cd-gpio", action="store_true", help="reject legacy native detect")
    parser.add_argument("tree", type=Path)
    args = parser.parse_args()
    try:
        read_local(args.tree, BOOT)
        check_routing(args.tree, require_cd_gpio=args.require_cd_gpio)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
