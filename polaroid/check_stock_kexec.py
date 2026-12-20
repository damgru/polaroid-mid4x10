"""Verify the absent kexec syscall on the matched stock ARM kernel, offline."""
import argparse
from pathlib import Path
import struct
import subprocess

from check_stock import require
from stock_kernel import SYMBOL_COUNT, decompress, kernel_symbols, matched_kernel

CONTROLS = {3: b"sys_read", 4: b"sys_write", 5: b"sys_open", 6: b"sys_close",
            20: b"sys_getpid", 88: b"sys_reboot"}
ALIASES = (b"sys_kexec_load", b"compat_sys_kexec_load")


def verify(raw, count=SYMBOL_COUNT):
    """Fail closed on an unfamiliar layout. Never export symbol values."""
    wanted = {b"sys_call_table", b"sys_ni_syscall", *ALIASES, *CONTROLS.values()}
    found = {}
    first = None
    for name, value in kernel_symbols(raw, count):
        if first is None:
            first = value
        require(b"kexec_file_load" not in name and b"machine_kexec" not in name,
                "unexpected kexec implementation")
        if name in wanted:
            require(name not in found, "ambiguous symbol")
            found[name] = value
    require(found.keys() == wanted, "missing syscall evidence")
    table = found[b"sys_call_table"] - first
    require(table % 4 == 0 and table + 348 * 4 <= len(raw), "invalid syscall table")
    for nr, symbol in CONTROLS.items():
        require(struct.unpack_from("<I", raw, table + 4 * nr)[0] == found[symbol],
                "ARM syscall control mismatch")
    stub = found[b"sys_ni_syscall"]
    require(all(found[name] == stub for name in ALIASES), "unexpected kexec handler")
    require(struct.unpack_from("<I", raw, table + 4 * 347)[0] == stub,
            "ARM syscall 347 is not the unimplemented stub")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        verify(decompress(matched_kernel(args.dtb, args.boot, args.recovery)))
    except (OSError, subprocess.SubprocessError):
        parser.error("check local inputs, fdtget and lzop")
    except ValueError as error:
        parser.error(str(error))
    print("Matched stock ARM kernel: syscall 347 (kexec_load) = sys_ni_syscall (ENOSYS)")
    print("No kexec_file_load or machine_kexec symbol. Bootloader support not assessed.")


if __name__ == "__main__":
    main()
