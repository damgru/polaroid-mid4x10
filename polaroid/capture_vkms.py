"""Read the single visible VKMS plane of the disposable 1 GiB ARM virt guest."""
import argparse
import mmap
import os
from pathlib import Path
import struct

from capture_win0 import WIDTH, HEIGHT, PAGE, encode_frame
from check_stock import require


# Non-LPAE virt, RAM at 0x40000000. Layout of the 7.3.9 VM build only.
BASE = 0xc0000000
RAM = 0x40000000


def page_offset(memory, address):
    """Walk ARM short descriptors for a kernel vmap page, not the linear map."""
    require(BASE <= address < 1 << 32 and address % PAGE == 0, "invalid vmap")
    l1 = struct.unpack_from("<I", memory, 0x4000 + 4 * (address >> 20))[0]
    require(l1 & 3 == 1 and RAM <= l1 < RAM * 2, "expected coarse page table")
    slot = (l1 & ~1023) - RAM + 4 * ((address >> 12) & 255)
    l2 = struct.unpack_from("<I", memory, slot)[0]
    require(l2 & 2 and RAM <= l2 < RAM * 2, "expected normal small page")
    return (l2 & ~4095) - RAM


def layout(memory, plane, funcs):
    def word(address):
        require(BASE <= address < 0xf0000000 and address % 4 == 0, "invalid kernel pointer")
        return struct.unpack_from("<I", memory, address - BASE)[0]

    require(word(plane + 100) == funcs, "wrong plane functions")
    state = word(plane + 892)
    require(word(state) == plane, "stale DRM plane")
    fb = word(state + 8)
    info = word(state + 220)
    require((word(fb + 96), word(fb + 100), word(fb + 56), word(fb + 72)) ==
            (WIDTH, HEIGHT, PAGE, 0), "expected native full-size buffer")
    fmt = word(word(fb + 48)).to_bytes(4, "little")
    require(fmt in (b"AB24", b"XB24"), "expected ABGR8888 or XBGR8888")
    start = word(info + 36)
    pages = [page_offset(memory, start + row * PAGE) for row in range(HEIGHT)]
    require(len(set(pages)) == HEIGHT, "aliased VKMS rows")
    return state, fb, pages, fmt


def capture(memory, funcs):
    require(len(memory) == RAM and BASE <= funcs < 0xf0000000, "unexpected VM layout")
    matches = []
    pos = 0
    while True:
        pos = memory.find(struct.pack("<I", funcs), pos + 1, 0x30000000)
        if pos < 0:
            break
        plane = BASE + pos - 100
        try:
            frame = layout(memory, plane, funcs)
        except ValueError:
            continue
        matches.append((plane, frame))
    require(len(matches) == 1, "expected exactly one active VKMS plane")
    plane, frame = matches[0]

    def read():
        return b"".join(memory[p:p + PAGE] for p in frame[2])

    data = read()
    require(data == read() and layout(memory, plane, funcs) == frame, "unstable frame")
    if frame[3] == b"AB24":
        require(data[3::4] == b"\xff" * (WIDTH * HEIGHT), "non-opaque pixels")
    return encode_frame(data, swap=True)


def from_vm(pid, disk, symbols):
    proc = Path("/proc") / str(pid)
    require(os.getuid() != 0 and proc.stat().st_uid == os.getuid() and
            (proc / "comm").read_text().strip() == "qemu-system-arm" and
            disk.name == "guest.raw" and disk.is_file() and
            b"if=none,id=sys,format=raw,file=" + os.fsencode(disk.resolve()) in
            (proc / "cmdline").read_bytes().split(b"\0"),
            "use your own disposable ARM VM and its exact guest.raw")
    entries = [p for p in (proc / "fd").iterdir()
               if os.readlink(p) == "/memfd:memory-backend-memfd (deleted)"]
    require(len(entries) == 1, "expected one QEMU memory backend")
    lines = symbols.read_text().splitlines()
    require("c0004000 A swapper_pg_dir" in lines, "unexpected page directory")
    funcs, = [int(line.split()[0], 16) for line in lines if line.endswith(" d vkms_plane_funcs")]
    with entries[0].open("rb") as stream:
        require(os.fstat(stream.fileno()).st_size == RAM, "expected 1 GiB")
        with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as memory:
            return capture(memory, funcs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("disk", type=Path)
    parser.add_argument("symbols", type=Path)
    parser.add_argument("png", type=Path)
    args = parser.parse_args()
    require(not args.png.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "review the capture outside the repository first")
    frame = from_vm(args.pid, args.disk, args.symbols)
    with os.fdopen(os.open(args.png, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(frame)
