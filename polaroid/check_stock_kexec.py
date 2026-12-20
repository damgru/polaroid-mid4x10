"""Verify the absent kexec syscall on the matched stock ARM kernel, offline."""
import argparse
from pathlib import Path
import struct
import subprocess

from check_stock import require
from stock_kernel import decompress, matched_kernel

# This layout is specific to the stream pinned by stock_kernel.decompress.
SYMBOL_COUNT = 82836
CONTROLS = {3: b"sys_read", 4: b"sys_write", 5: b"sys_open", 6: b"sys_close",
            20: b"sys_getpid", 88: b"sys_reboot"}
ALIASES = (b"sys_kexec_load", b"compat_sys_kexec_load")


def align(n):
    return (n + 15) & ~15


def verify(raw, count=SYMBOL_COUNT):
    """Fail closed on an unfamiliar layout. Never export symbol values."""
    header = struct.pack("<I12x", count)
    start = raw.find(header)
    require(start >= 4 * count and raw.count(header) == 1, "unexpected symbol count field")
    addresses = struct.unpack_from(f"<{count}I", raw, start - 4 * count)
    require(all(a <= b for a, b in zip(addresses, addresses[1:])), "unordered symbols")

    # ARM 3.10 kallsyms uses a byte length and a marker every 256 names.
    base = pos = start + len(header)
    markers = []
    for i in range(count):
        if i % 256 == 0:
            markers.append(pos - base)
        require(pos < len(raw) and raw[pos], "bad compressed name")
        pos += 1 + raw[pos]
    pos = align(pos)
    require(raw.startswith(struct.pack(f"<{len(markers)}I", *markers), pos), "bad name markers")
    pos = tokens_start = align(pos + 4 * len(markers))
    tokens, offsets = [], []
    for _ in range(256):
        end = raw.find(b"\0", pos)
        require(end >= pos and pos - tokens_start <= 65535, "bad token")
        offsets.append(pos - tokens_start)
        tokens.append(raw[pos:end])
        pos = end + 1
    require(raw.startswith(struct.pack("<256H", *offsets), align(pos)), "bad token index")

    wanted = {b"sys_call_table", b"sys_ni_syscall", *ALIASES, *CONTROLS.values()}
    found = {}
    pos = base
    for value in addresses:
        end = pos + 1 + raw[pos]
        name = b"".join(tokens[i] for i in raw[pos + 1:end])[1:]  # skip symbol type
        pos = end
        require(b"kexec_file_load" not in name and b"machine_kexec" not in name,
                "unexpected kexec implementation")
        if name in wanted:
            require(name not in found, "ambiguous symbol")
            found[name] = value
    require(found.keys() == wanted, "missing syscall evidence")
    table = found[b"sys_call_table"] - addresses[0]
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
