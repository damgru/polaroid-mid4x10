#!/usr/bin/env python3
"""Read two private PAX captures without extracting archive paths or following links."""
import argparse
import base64
from collections import Counter
import hashlib
import io
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from check_stock import require

LIMIT = 128 * 1024**2


def check_db(data, wal=None, journal=None):
    # Use fixed local names. SQLite may recover a journal or rebuild shared memory.
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "db"
        path.write_bytes(data)
        for suffix, payload in (("-wal", wal), ("-journal", journal)):
            if payload is not None:
                (Path(work) / ("db" + suffix)).write_bytes(payload)
        db = sqlite3.connect(path)
        try:
            db.execute("PRAGMA trusted_schema=OFF")

            def unavailable(left, right):
                raise ValueError("Android collation needed for index comparison")

            # Empty Android indexes can require registration even without comparisons.
            for name in ("PHONEBOOK", "LOCALIZED", "UNICODE"):
                db.create_collation(name, unavailable)
            require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite integrity failure")
        finally:
            db.close()


def check_owner(archive):
    """The audited 5.1.1 snapshot has a single, fully initialized owner."""
    def record(name):
        try:
            member = archive.getmember("data/system/users/" + name)
            require(member.isreg() and 0 < member.size <= 4096, "invalid owner file")
            require((member.uid, member.gid, member.mode) == (1000, 1000, 0o600),
                    "wrong owner permissions")
            require(member.pax_headers.get("SCHILY.xattr.security.selinux") ==
                    "u:object_r:system_data_file:s0\0", "wrong owner label")
            data = archive.extractfile(member).read()
            require(b"<!DOCTYPE" not in data, "unexpected XML declaration")
            return ET.fromstring(data.decode("utf-8"))
        except (KeyError, ET.ParseError, UnicodeError) as exc:
            raise ValueError("unreadable owner record") from exc

    users = record("userlist.xml")
    require(users.tag == "users" and [u.get("id") for u in users.findall("user")] == ["0"],
            "expected one registered owner")
    owner = record("0.xml")
    require(owner.tag == "user" and owner.get("id") == "0" and owner.get("serialNumber") == "0"
            and owner.get("flags") == "19" and owner.get("partial", "false") == "false",
            "unexpected owner profile")


def validate(archive):
    entries = {}
    counts = Counter()
    files = {}
    for member in archive:
        path = member.name
        parts = path.split("/")
        require(parts[0] == "data" and not set(parts) & {"", ".", ".."} and path not in entries,
                "unexpected or duplicate path")
        require(path == "data" and member.isdir() or entries.get(path.rpartition("/")[0]) == tarfile.DIRTYPE,
                "missing parent or non-directory parent")
        entries[path] = member.type
        attrs = member.pax_headers
        label = "security.selinux"
        require("SCHILY.xattr." + label in attrs, "missing SELinux label")
        for key, value in attrs.items():
            if key.startswith("SCHILY.xattr."):
                raw = value.encode("utf-8", "surrogateescape")
                require(attrs.get("LIBARCHIVE.xattr." + key.removeprefix("SCHILY.xattr.")) == base64.b64encode(raw).decode().rstrip("="),
                        "inconsistent extended attributes")
        if member.isdir():
            counts["directories"] += 1
        elif member.issym():
            counts["symlinks"] += 1
        else:
            require(member.isreg() and 0 <= member.size <= LIMIT and not member.sparse, "unexpected file type")
            data = archive.extractfile(member).read()
            require(len(data) == member.size, "short file")
            require(not any(data[i:i+4] == b"!RR!" for i in range(0, len(data), 512)), "read error marker")
            files[path] = data
            counts["files"] += 1
            counts["bytes"] += len(data)
    for path, data in files.items():
        if data.startswith(b"SQLite format 3\0"):
            check_db(data, files.get(path + "-wal"), files.get(path + "-journal"))
            counts["databases"] += 1
        if path.endswith(".apk"):
            with zipfile.ZipFile(io.BytesIO(data)) as apk:
                require(sum(i.file_size for i in apk.infolist()) <= LIMIT and apk.testzip() is None,
                        "unexpected APK size or ZIP error")
            counts["apks"] += 1
    return counts, sorted(hashlib.sha256(data).hexdigest() for p, data in files.items() if p.startswith("data/media/"))


def verify(first, second, media):
    require(not first.samefile(second), "expected independent files")
    hashes = []
    for path in (first, second):
        require(path.is_file() and 0 < path.stat().st_size <= LIMIT, "expected private regular archive")
        with path.open("rb") as stream:
            hashes.append(hashlib.file_digest(stream, "sha256").digest())
    require(hashes[0] == hashes[1], "capture mismatch")
    with tarfile.open(first, "r:") as archive:
        counts, actual = validate(archive)
        check_owner(archive)
    expected = sorted(line.split()[0] for line in media.read_text().splitlines() if line.strip())
    require(len(expected) == 7 and expected == actual, "shared media mismatch")
    require(counts == Counter(files=384, directories=352, symlinks=97, databases=40, apks=4, bytes=61961820),
            "different inventory from the audited snapshot")
    print("Matching logical archives, owner records, 40 SQLite integrity checks, four APK ZIP checks and seven media hashes passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("first", "second", "media"):
        parser.add_argument(key, type=Path)
    try:
        verify(**vars(parser.parse_args()))
    except (OSError, ValueError, tarfile.TarError, sqlite3.Error, zipfile.BadZipFile) as exc:
        raise SystemExit(f"Private snapshot verification failed ({type(exc).__name__})") from None
