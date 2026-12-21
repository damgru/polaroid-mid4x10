"""Android 17 UprobeStats console evidence and negative controls."""
import os
from pathlib import Path
import unittest

from check_uprobe import check, LOADING


class GenericTest(unittest.TestCase):
    def test_missing_monitor(self):
        from qemu_early import early
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor"):
            early(Path("."), check_generic_uprobes=True)

    def test_android_loader(self):
        tag = b"UprobeStatsBpfLoad: "
        detail = tag + b"prog /sys/fs/bpf/uprobestats/prog_GenericInstrumentation_uprobe_call_detail id 2"
        timestamp = detail.replace(b"detail id 2", b"timestamp id 3")
        rows = [b"init: ... started service 'bpfloader' has pid 34", tag + LOADING,
                tag + b"map /sys/fs/bpf/uprobestats/map_GenericInstrumentation_call_detail_buf id 1",
                tag + b"map /sys/fs/bpf/uprobestats/map_GenericInstrumentation_call_timestamp_buf id 2",
                detail, timestamp]
        rows.extend(timestamp.replace(b" id 3", f"_{i} id {i+3}".encode()) for i in range(1, 6))
        rows.extend([tag + b"loading optional ELF object Other.o", tag + b"Failed to load object: Other.o",
                     b"init: Service 'bpfloader' (pid 34) exited with status 0 waiting took 1 seconds",
                     b"init: ... started service 'zygote' has pid 36",
                     b"init: ... started service 'surfaceflinger' has pid 37"])
        log = b"\r\n".join(rows)
        check(log)
        for i in (*range(11), 13, 14, 15):
            with self.subTest(missing=i), self.assertRaises(ValueError):
                check(log.replace(rows[i], b""))
        for bad in (log + b"\n" + log, log.replace(b"(pid 34)", b"(pid 35)"),
                    log.replace(b"id 8", b"id 7"), log.replace(b"status 0", b"status 1"),
                    log.replace(detail, detail + b"\n" + detail),
                    log.replace(detail, detail + b"\n" + tag + b"Failed to load programs"),
                    log.replace(detail, detail + b"\n" + tag + b"Failed to load object: GenericInstrumentation.o")):
            with self.assertRaises(ValueError):
                check(bad)

    def test_require_all_objects(self):
        from check_uprobe import OBJECTS
        from qemu_early import early
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor"):
            early(Path("."), check_all_uprobes=True)
        tag = b"UprobeStatsBpfLoad: "
        rows = [b"init: ... started service 'bpfloader' has pid 34"]
        ids = {b"map": 0, b"prog": 0}
        for obj, groups in OBJECTS.items():
            rows.append(tag + LOADING.replace(b"GenericInstrumentation", obj))
            for kind, entries in zip(ids, groups):
                for name in sorted(entries):
                    ids[kind] += 1
                    rows.append(tag + kind + b" /sys/fs/bpf/uprobestats/" + kind + b"_" + obj + b"_" +
                                name + b" id " + str(ids[kind]).encode())
        self.assertEqual(ids, {b"map": 15, b"prog": 25})
        rows.extend([b"init: Service 'bpfloader' (pid 34) exited with status 0 waiting",
                     b"init: ... started service 'zygote' has pid 36",
                     b"init: ... started service 'surfaceflinger' has pid 37"])
        log = b"\n".join(rows)
        check(log, all_objects=True)
        for row in rows:
            with self.subTest(missing=row), self.assertRaises(ValueError):
                check(log.replace(row, b""), all_objects=True)
        for bad in (log.replace(b"id 25", b"id 24"), log.replace(b"prog_ArtTest", b"prog_ProcessManagement"),
                    log.replace(rows[5], rows[5] + b"\n" + tag + b"Failed to load programs"),
                    log + b"\n" + rows[3], log.replace(rows[5], rows[5] + b"\n" + rows[5])):
            with self.assertRaises(ValueError):
                check(bad, all_objects=True)

    @unittest.skipUnless(os.getenv("UPROBE_ALL_LOG") and os.getenv("UPROBE_LOG"), "requires both guest profiles")
    def test_full_guest(self):
        check(Path(os.environ["UPROBE_ALL_LOG"]).read_bytes(), all_objects=True)
        old = Path(os.environ["UPROBE_LOG"]).read_bytes()
        check(old)
        with self.assertRaises(ValueError):
            check(old, all_objects=True)

    @unittest.skipUnless(os.getenv("UPROBE_LOG"), "requires private Android boot console")
    def test_guest(self):
        check(Path(os.environ["UPROBE_LOG"]).read_bytes())
