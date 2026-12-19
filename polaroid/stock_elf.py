"""Reconstruct three damaged library ranges in the known stock image only."""
from dataclasses import dataclass
import hashlib
import struct

from audit_system import MARKER, SECTOR
from check_stock import require


@dataclass(frozen=True)
class Library:
    path: str
    block: int
    length: int
    mirror: int
    mirror_length: int
    gap: int
    donor_digest: str
    result_digest: str


MDNS = Library("/lib/libmdnssd.so", 111698, 21688, 267035, 21612, 14336,
               "a2e2374888a4dce87ce01f9b9043c7d202ae080c561875215c711d8c16ccbe4e",
               "2ce47e554d0f864b4a25e3a130b79fe9c88e36b489b56c3fa64f608d8df551d4")
PAC = Library("/lib/libpac.so", 112293, 3969228, 267760, 3969228, 1622016,
              "ebd0a25b474f9386d4d98f5c1ec2cd1ecf139a6f5eb7af721b3e171553599832",
              "2112793493db49749a9e61135ea91e07240ddd205f2a177a43c47c7170a54637")
AAC = Library("/lib/libstagefright_soft_aacenc.so", 116720, 288012, 271508, 287920, 284672,
              "67a9dcf5eae8fccc086bf17209e37051ca4936acae53727825fe80e26349c953",
              "726ec13662e05e8b45b4c2ac9cba8c5f38fd3510826d098ffe9595aea14566c7")
LIBRARIES = (MDNS, PAC, AAC)
GAP_BYTES = 4 * SECTOR


def sections(data):
    require(data[:7] == b"\x7fELF\x01\x01\x01" and data[16:20] == b"\x03\0\x28\0",
            "expected little-endian ARM shared library")
    start = struct.unpack_from("<I", data, 32)[0]
    size, count, strings = struct.unpack_from("<HHH", data, 46)
    require(size == 40 and strings < count and start + size * count == len(data),
            "unexpected section headers")
    headers = list(struct.iter_unpack("<10I", data[start:]))
    offset, length = headers[strings][4:6]
    names = data[offset:offset + length]
    result = {}
    for header in headers:
        end = names.find(b"\0", header[0])
        require(end >= 0, "missing section name")
        name = names[header[0]:end]
        require(name not in result, "duplicate section")
        result[name] = header[3:6]
    return result


def gold_table(data, layout):
    """Derive every ARM gold GOT word from undamaged relocation and PLT metadata."""
    def records(key):
        _, pos, size = layout[key]
        return struct.iter_unpack("<II", data[pos:pos + size])

    base, start, size = layout[b".got"]
    reserved = dict(records(b".dynamic"))[3]  # DT_PLTGOT
    require(base <= reserved <= base + size - 12, "invalid GOT reserved slots")
    glob = sorted(addr for addr, info in records(b".rel.dyn")
                  if base <= addr < base + size and info & 255 == 21)
    jumps = [addr for addr, info in records(b".rel.plt") if info & 255 == 22]
    require(glob == list(range(base, reserved, 4)) and
            jumps == list(range(reserved + 12, base + size, 4)), "unsupported ARM relocation layout")
    # The global data slots and three reserved words start at zero.
    return bytes(reserved + 12 - base) + struct.pack("<I", layout[b".plt"][0]) * len(jumps)


def restore(spec, primary, donor):
    require(spec in LIBRARIES and len(primary) == spec.length and len(donor) == spec.mirror_length,
            "unexpected library length")
    require(hashlib.sha256(donor).hexdigest() == spec.donor_digest, "different donor library")
    end = spec.gap + GAP_BYTES
    offsets = range(spec.gap, end, SECTOR)
    require(all(primary.startswith(MARKER, i) and not donor.startswith(MARKER, i)
                for i in offsets), "unexpected library damage")
    result = primary[:spec.gap] + donor[spec.gap:end] + primary[end:]
    require(hashlib.sha256(result).hexdigest() == spec.result_digest, "different reconstructed library")
    layout, other = sections(result), sections(donor)
    # Compare every byte, except known packaging variations and donor-only bad sectors.
    compare = bytearray(donor)
    if spec == PAC:
        require(layout == other and layout[b".gnu_debuglink"] == (0, 0x3c8be4, 16),
                "unexpected PAC debug link")
        compare[0x3c8bf0:0x3c8bf4] = result[0x3c8bf0:0x3c8bf4]
        for sector in (4620, 4636, 4660):
            for i in range(sector * SECTOR, sector * SECTOR + GAP_BYTES, SECTOR):
                require(donor.startswith(MARKER, i), "unexpected PAC donor damage")
                compare[i:i + SECTOR] = result[i:i + SECTOR]
    else:
        # The older stripped builds lack .gnu_debuglink. Preserve the stock headers.
        ignored = {b".gnu_debuglink", b".shstrtab"}
        require({k: v for k, v in layout.items() if k not in ignored} ==
                {k: v for k, v in other.items() if k not in ignored}, "different ELF sections")
        tail = layout[b".gnu_debuglink"][1]
        require(tail == other[b".shstrtab"][1] and tail >= end, "different ELF tail")
        compare[32:36] = result[32:36]
        compare[48:52] = result[48:52]
        compare[tail:] = result[tail:]
        if spec == AAC:
            # Only the compiler date/time strings differ in the loaded constants.
            for pos, length in ((0x3437d, 11), (0x34389, 8), (0x343a7, 8), (0x344bf, 8), (0x344d7, 8)):
                compare[pos:pos + length] = result[pos:pos + length]
            _, pos, size = layout[b".got"]
            require(pos == 0x456e0 and pos + size == AAC.gap + GAP_BYTES, "unexpected AAC GOT")
            require(gold_table(result, layout) == result[pos:pos + size], "AAC GOT mismatch")
    require(compare == result, "unexpected difference between library builds")
    return result
