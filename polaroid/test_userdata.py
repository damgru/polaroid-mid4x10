"""Private archive verification, using synthetic inputs by default."""
import base64
import io
import os
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest

from check_userdata import check_owner, validate, verify


def inventory(entries, owner=False):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:") as out:
        for path, data in [("data", None), *entries]:
            meta = tarfile.TarInfo(path)
            if owner:
                meta.uid = meta.gid = 1000
                meta.mode = 0o600
            label = "u:object_r:system_data_file:s0\0"
            meta.pax_headers = {"SCHILY.xattr.security.selinux": label,
                                "LIBARCHIVE.xattr.security.selinux": base64.b64encode(label.encode()).decode().rstrip("=")}
            if data is None:
                meta.type = tarfile.DIRTYPE
            elif isinstance(data, str):
                meta.type = tarfile.SYMTYPE
                meta.linkname = data
            else:
                meta.size = len(data)
            out.addfile(meta, io.BytesIO(data) if isinstance(data, bytes) else None)
    payload.seek(0)
    with tarfile.open(fileobj=payload, mode="r:") as archive:
        if owner:
            check_owner(archive)
        return validate(archive)


class UserdataTest(unittest.TestCase):
    def test_refuse_aliases_and_read_errors(self):
        for entries in ([("data/../test", b"x")], [("data/link", "/tmp"), ("data/link/test", b"x")],
                        [("data/test", b""), ("data/test", b"")], [("data/test", bytes(512) + b"!RR!")]):
            with self.assertRaises(ValueError):
                inventory(entries)

    def test_owner_registration(self):
        listing = b'<users><user id="0"/></users>'
        profile = b'<user id="0" serialNumber="0" flags="19"/>'

        def check(users, record):
            inventory([("data/system", None), ("data/system/users", None),
                       ("data/system/users/userlist.xml", users),
                       ("data/system/users/0.xml", record)], owner=True)

        check(listing, profile)
        for users, record in [(b"<users/>", profile), (listing, bytes(200)),
                              (listing, profile.replace(b'id="0"', b'id="1"')),
                              (listing, profile.replace(b'/>', b' partial="true"/>')),
                              (listing, "/tmp/profile")]:
            with self.subTest(users=users, record=record), self.assertRaises(ValueError):
                check(users, record)

    def test_sqlite_and_media(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE sample (n INTEGER)")
            db.close()
            counts, media = inventory([("data/db", path.read_bytes()), ("data/media", None),
                                       ("data/media/test", b"abc"), ("data/user", "/data/data")])
            self.assertEqual(counts["databases"], 1)
            self.assertEqual(counts["symlinks"], 1)
            self.assertEqual(len(media), 1)
            with self.assertRaises(sqlite3.DatabaseError):
                inventory([("data/db", path.read_bytes()[:150])])

    @unittest.skipUnless(os.getenv("USERDATA_PRIVATE"), "requires private PAX pair and media manifest")
    def test_private_captures(self):
        folder = Path(os.environ["USERDATA_PRIVATE"])
        verify(folder / "logical/userdata-a.tar", folder / "logical/userdata-b.tar", folder / "MEDIA.SHA256")
