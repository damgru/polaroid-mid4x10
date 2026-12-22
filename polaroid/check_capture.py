"""Cross-check the private Android 5.1.1 collector streams against a PAX archive."""
import hashlib
import re
import stat
import struct
import tarfile

from check_stock import require
from check_userdata import LIMIT


def compare(copy, meta, archive):
    def take(size):
        require(size <= LIMIT, "oversized capture field")
        data = copy.read(size)
        require(len(data) == size and meta.read(size) == data, "capture metadata mismatch")
        return data

    def item():
        size, = struct.unpack("<I", take(4))
        require(size <= 4096, "oversized capture string")
        return take(size)

    require(copy.read(4) == b"COPY" and meta.read(4) == b"META", "wrong capture format")
    entries = iter(archive)
    sockets = 0
    while path := item():
        mode, uid, gid, _, links, size, sec, ns, change, cns = struct.unpack("<10Q", take(80))
        attrs = {}
        while key := item():
            require(key not in attrs, "duplicate capture attribute")
            attrs[key] = item()
        if stat.S_ISSOCK(mode):
            sockets += 1
            continue
        entry = next(entries, None)
        require(entry is not None and path.startswith(b".") and b"data" + path[1:] == entry.name.encode(), "capture path mismatch")
        require((entry.mode, entry.uid, entry.gid) == (stat.S_IMODE(mode), uid, gid),
                "capture permissions mismatch")
        headers = entry.pax_headers
        require(headers.get("mtime") == f"{sec}.{ns:09d}" and headers.get("ctime") == f"{change}.{cns:09d}",
                "capture timestamps mismatch")
        stored = {k.removeprefix("SCHILY.xattr.").encode(): v.encode("utf-8", "surrogateescape")
                  for k, v in headers.items() if k.startswith("SCHILY.xattr.")}
        require(attrs == stored, "capture attributes mismatch")
        if stat.S_ISREG(mode):
            require(entry.isreg() and links == 1 and size == entry.size <= LIMIT,
                    "capture file mismatch")
            require(copy.read(size) == archive.extractfile(entry).read(), "capture content mismatch")
        elif stat.S_ISLNK(mode):
            require(entry.issym() and item() == entry.linkname.encode(), "capture link mismatch")
        else:
            require(stat.S_ISDIR(mode) and entry.isdir(), "capture type mismatch")
    require(sockets == 1 and next(entries, None) is None, "capture inventory mismatch")
    require(take(4) == b"DONE" and not copy.read(1) and not meta.read(1), "bad capture trailer")


def check_sources(folder, archive_path):
    # Never open paths supplied by the checksum file.
    expected = {}
    for line in (folder / "checksums.private").read_text().splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ((?:first|second)\.(?:before|copy|after))", line)
        require(match and match[2] not in expected, "invalid capture checklist")
        expected[match[2]] = match[1]
    require(len(expected) == 6, "incomplete capture checklist")
    seen = set()
    for name, digest in expected.items():
        path = folder / name
        info = path.lstat()
        identity = info.st_dev, info.st_ino
        require(stat.S_ISREG(info.st_mode) and identity not in seen and 0 < info.st_size <= LIMIT,
                "invalid capture file")
        seen.add(identity)
        baseline = expected["first.copy" if name.endswith(".copy") else "first.before"]
        with path.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == digest == baseline,
                    "capture digest mismatch")
    # Both COPY streams, all four inventories and both PAX files have
    # already been compared within their groups.
    with (folder / "first.copy").open("rb") as copy, (folder / "first.before").open("rb") as meta, \
            tarfile.open(archive_path, "r:") as archive:
        compare(copy, meta, archive)
