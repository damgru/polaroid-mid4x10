"""Require a committed WAL on first boot and a durable checkpoint on restart."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from ram import sd_card, system_disk


class DatabaseTest(unittest.TestCase):
    def test_sqlite_wal_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.db"
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
                db.executescript("CREATE TABLE sample(value INTEGER); INSERT INTO sample VALUES(42);")
                base = path.read_bytes()
                wal = Path(tmp, "sample.db-wal").read_bytes()
                sd_card.verify_database(base, wal, False)
                for data in ((base, wal, True), (base, b"", False), (base, wal[:-4096], False)):
                    with self.assertRaises((ValueError, sqlite3.DatabaseError)):
                        sd_card.verify_database(*data)
                db.execute("UPDATE sample SET value=43")
                db.commit()
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
                checkpoint = path.read_bytes()
                sd_card.verify_database(checkpoint, b"", True)
                with self.assertRaises(ValueError):
                    sd_card.verify_database(checkpoint, wal, False)
                db.execute("UPDATE sample SET value=44")
                db.commit()
            with self.assertRaises(ValueError):
                sd_card.verify_database(path.read_bytes(), b"", True)

    def test_sqlite_process(self):
        name = b"exec 5 (/system/bin/sqlite/lock-test)"
        log = (b"SVC_EXEC service '" + name + b"' pid 123 (uid 2000 gid 2000+0 context u:r:shell:s0) started\n"
               b"Service '" + name + b"' (pid 123) exited with status 0 waiting took 0.6 seconds\n")
        system_disk.verify_sqlite(log)
        for token in (b"uid 2000", b"u:r:shell:s0", b"(pid 123)", b"status 0", b"lock-test"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                system_disk.verify_sqlite(log.replace(token, b"wrong"))
