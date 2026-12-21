"""Private RK3126 SD boot block fixture built with the pinned vendor formatter."""
import hashlib
from pathlib import Path
import subprocess
import tempfile

from check_miniloader import PACKAGE_SIZE, flash_sections
from check_stock import BLOCK, read_local, require

# Only a reproducible public-input block is permitted, never an eMMC prefix.
SIZE = 136 * BLOCK
HEADER_DIGEST = "44f3e9cbf3f0ba5133d559ef1c75dd5f21a8b92431839ab1b5b1279aace6ed14"
DIGEST = "a2e8e26f8a17b9524c1c7d202a9ab7301b79a546bcb84197e669c66486f273af"
SOURCES = {
    "main.cpp": "0c6e042911c0b330d72dbe8b130a22cfa6bda39dba32758b5e514a61e53432e2",
    "DefineHeader.h": "1527d412bee95bcf7833ee48e966d9aae568f0c0f84257f6412ff02f00398aee",
    "crc.cpp": "d9ab13ddc94f5d476980bfb7ead186fa8f1b8f602d3803ead78e02fe05dbae47",
}
WRAPPER = b"""
#include "crc.cpp"
#define SECTOR_SIZE 512
static_assert(sizeof(RK28_IDB_SEC0) == 512 && sizeof(RK28_IDB_SEC1) == 512 &&
              sizeof(RK28_IDB_SEC2) == 512 && sizeof(RK28_IDB_SEC3) == 512);
"""
DRIVER = b"""
int main() {
    BYTE ddr[4096], loader[63488], block[136 * SECTOR_SIZE] = {};
    if (fread(ddr, 1, sizeof ddr, stdin) != sizeof ddr ||
        fread(loader, 1, sizeof loader, stdin) != sizeof loader ||
        fgetc(stdin) != EOF) return 1;
    if (make_idb_block_data(ddr, loader, block, 8, 124, sizeof ddr, sizeof loader, false))
        return 2;
    return fwrite(block, 1, sizeof block, stdout) == sizeof block ? 0 : 3;
}
"""


def source(folder, name):
    path = folder / name
    require(not path.is_symlink(), "expected regular source")
    data = read_local(path, 256 * 1024)
    require(hashlib.sha256(data).hexdigest() == SOURCES[name], "unexpected vendor source " + name)
    return data


def build(folder, package):
    image = read_local(package, PACKAGE_SIZE)
    ddr, loader = flash_sections(image)
    require(image[44] == 0, "unexpected package flags")
    # Compile only the ID block formatter. No USB client, transport or device I/O.
    header = source(folder, "DefineHeader.h")
    header = header.replace(b"#include <libusb.h>", b"").replace(b'#include "Property.hpp"', b"")
    main = source(folder, "main.cpp")
    formatter = main[main.index(b"bool make_sector_0("):main.index(b"bool check_device_type(")]
    # Set the normal SD boot mode before the vendor calculates sector checksums.
    tag = b"pSec1->uiChipTag = 0x38324B52;"
    require(formatter.count(tag) == 1, "unexpected sector formatter")
    formatter = formatter.replace(tag, tag + b"\n\tpSector[104] = 1;")
    with tempfile.TemporaryDirectory() as folder_tmp:
        tmp = Path(folder_tmp)
        (tmp / "DefineHeader.h").write_bytes(header)
        (tmp / "crc.cpp").write_bytes(source(folder, "crc.cpp"))
        (tmp / "format.cpp").write_bytes(WRAPPER + formatter + DRIVER)
        subprocess.run(["g++", "-std=c++17", "-O2", "format.cpp", "-o", "format"],
                       cwd=tmp, check=True, timeout=60)
        block = subprocess.run(["./format"], cwd=tmp, input=ddr + loader,
                               stdout=subprocess.PIPE, timeout=10, check=True).stdout
    require(len(block) == 136 * BLOCK and block[4 * BLOCK:] == ddr + loader,
            "unexpected ID block payload")
    verify(block)
    return block


def verify(block):
    require(len(block) == SIZE and block[616:620] == bytes((1, 0, 0, 0)) and
            hashlib.sha256(block).hexdigest() == DIGEST, "unexpected normal SD ID block")


def verify_record(disk, record):
    """Validate all 136 sectors when the driver reads only the first four."""
    require(len(record) == 4 * BLOCK and hashlib.sha256(record).hexdigest() == HEADER_DIGEST,
            "expected the complete normal SD selector record")
    position = disk.tell()
    try:
        disk.seek(64 * BLOCK)
        block = disk.read(SIZE)
        require(record == block[:4 * BLOCK], "SD header changed")
        verify(block)
    finally:
        disk.seek(position)
