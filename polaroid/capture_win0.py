"""Capture one stable RGB frame from a disposable local RK3126 QEMU guest."""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import struct
import tempfile

from check_audio_boot import _png
from check_stock import require


WIDTH, HEIGHT, PAGE = 1024, 600, 4096


def layout(registers, read):
    """Translate only the visible page-aligned WIN0 rows through the v1 IOMMU."""
    vop, (base, status) = registers()
    control = vop[0]
    start = vop[8]
    size = ((HEIGHT - 1) << 16) | (WIDTH - 1)
    require(control & 0x4000003b == 1 and status & 5 == 1 and vop[11] & 1024 and
            vop[12] & 0xffff == WIDTH and vop[13] & 0x1fff1fff == size and
            vop[14] & 0x0fff0fff == size and start % PAGE == 0 and
            start + HEIGHT * PAGE <= 1 << 32, "expected single full-size RGB WIN0")
    tables = {}

    def table(address):
        if address not in tables:
            tables[address] = struct.unpack("<1024I", read(address, PAGE))
        return tables[address]

    pages = []
    for address in range(start, start + HEIGHT * PAGE, PAGE):
        dte = table(base)[address >> 22]
        require(dte & 1, "unmapped directory entry")
        pte = table(dte & ~4095)[(address >> 12) & 1023]
        require(pte & 3 == 3, "unreadable WIN0 page")
        pages.append(pte & ~4095)
    require(len(set(pages)) == HEIGHT and not tables.keys() & set(pages), "aliased scanout")
    return pages, bool(control & (1 << 15))


def capture(registers, read):
    pages, swap = layout(registers, read)
    runs = []
    for page in pages:
        if runs and sum(runs[-1]) == page:
            runs[-1][1] += PAGE
        else:
            runs.append([page, PAGE])

    def sample():
        return b"".join(read(addr, size) for addr, size in runs)

    data = sample()
    require(len(data) == HEIGHT * PAGE and data == sample() and
            (pages, swap) == layout(registers, read), "frame changed during capture")
    return encode_frame(data, swap)


def encode_frame(data, swap):
    require(len(data) == WIDTH * HEIGHT * 4, "unexpected frame length")
    rgb = bytearray(WIDTH * HEIGHT * 3)
    for channel, offset in enumerate((0, 1, 2) if swap else (2, 1, 0)):
        rgb[channel::3] = data[offset::4]
    require(rgb != rgb[:3] * (WIDTH * HEIGHT), "solid frame")
    return _png(WIDTH, HEIGHT, b"".join(b"\0" + rgb[i:i + WIDTH * 3]
                                       for i in range(0, len(rgb), WIDTH * 3)))


def from_vm(endpoint):
    require(endpoint.is_socket() and endpoint.stat().st_uid == os.getuid(), "use your local VM socket")
    with socket.socket(socket.AF_UNIX) as sock, tempfile.TemporaryDirectory() as tmp:
        sock.settimeout(8)
        sock.connect(str(endpoint))
        with sock.makefile("rb") as stream:
            require("QMP" in json.loads(stream.readline()), "expected QMP")

            def command(name, **args):
                sock.sendall(json.dumps({"execute": name, "arguments": args}).encode() + b"\n")
                while True:
                    message = json.loads(stream.readline())
                    if "event" not in message:
                        require("return" in message, "QMP request failed")
                        return message["return"]

            def words(count, address):
                result = command("human-monitor-command",
                                 **{"command-line": f"xp /{count}wx 0x{address:x}"})
                values = [int(x, 16) for x in re.findall(r"0x[0-9a-f]{8}", result)]
                require(len(values) == count, "short register read")
                return values

            def read(address, size):
                require(0x60000000 <= address <= 0xa0000000 - size and address % PAGE == 0 and
                        0 < size <= PAGE * HEIGHT and size % PAGE == 0, "outside guest RAM")
                part = Path(tmp) / "rows"
                command("pmemsave", val=address, size=size, filename=str(part))
                data = part.read_bytes()
                part.unlink()
                require(len(data) == size, "short page read")
                return data

            command("qmp_capabilities")
            return capture(lambda: (words(16, 0x1010e000), words(2, 0x1010e300)), read)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", type=Path)
    parser.add_argument("png", type=Path)
    args = parser.parse_args()
    require(not args.png.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "review the capture outside the repository first")
    frame = from_vm(args.socket)
    with os.fdopen(os.open(args.png, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(frame)
