"""Check the HYM8563 interrupt path in the matched stock ARM images."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess

from check_radio import cells
from check_stock import require
from stock_kernel import decompress, kernel_symbols, matched_kernel

RTC = "/i2c@20072000/rtc@51"
BANK = "/pinctrl@20008000/gpio3@20088000"


def verify_probe(raw):
    wanted = {b"hym8563_probe", b"hym8563_wakeup_irq", b"of_gpio_simple_xlate",
              b"of_get_named_gpio_flags", b"__gpio_to_irq", b"devm_request_threaded_irq",
              b"irq_set_irq_wake"}
    symbols = kernel_symbols(raw)
    _, base = next(symbols)
    offsets = {}
    for name, addr in symbols:
        if name in wanted:
            require(name not in offsets and 0 <= addr - base < len(raw), "invalid RTC symbol")
            offsets[name] = addr - base
    require(offsets.keys() == wanted, "missing RTC symbols")
    probe = offsets[b"hym8563_probe"]
    xlate = offsets[b"of_gpio_simple_xlate"]
    require(probe + 0x258 <= len(raw), "truncated RTC probe")

    # Pin the reviewed data flow, including the GPIO flags output at sp+20,
    # its reload into r3, the OR with IRQF_ONESHOT and store to argument 5.
    require(hashlib.sha256(raw[probe+0x174:probe+0x1f0]).hexdigest() ==
            "7e5d3a5bf78c795a8eea9cc7904f8ef2da3c1d406cc7eebaea65d016ce7957dd",
            "unrecognized RTC interrupt request")
    require(hashlib.sha256(raw[xlate+0x38:xlate+0x5c]).hexdigest() ==
            "146e08d85064a7269dda84036adb5c3e4564771d7709622879c0c907a506b7fc",
            "unrecognized simple GPIO translation")
    prop, handler = struct.unpack_from("<II", raw, probe + 0x250)
    require(prop >= base and raw.startswith(b"irq_gpio\0", prop - base), "unexpected GPIO property")
    require(handler - base == offsets[b"hym8563_wakeup_irq"], "unexpected RTC IRQ handler")
    for pos, target in ((0x180, b"of_get_named_gpio_flags"), (0x190, b"__gpio_to_irq"),
                        (0x1c0, b"devm_request_threaded_irq"), (0x1ec, b"irq_set_irq_wake")):
        pc = probe + pos
        bl, = struct.unpack_from("<I", raw, pc)
        displacement = ((bl & 0xffffff) ^ 0x800000) - 0x800000
        require(bl >> 24 == 0xeb and pc + 8 + 4 * displacement == offsets[target],
                "unexpected RTC call target")


def verify_tree(tree):
    bank, pin, flags = cells(tree, RTC, "irq_gpio")
    require((bank,) == cells(tree, BANK, "phandle") and (pin, flags) == (11, 2),
            "unexpected RTC GPIO or flags")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        verify_probe(decompress(matched_kernel(args.dtb, args.boot, args.recovery)))
        verify_tree(args.dtb)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print("HYM8563 GPIO3_B3, DT flags 2 plus ONESHOT with simple GPIO translation. No physical wake test.")
