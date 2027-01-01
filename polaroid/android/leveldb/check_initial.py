"""Check first publication of CURRENT and recovery with either AOSP LevelDB build."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def interrupted_creation(root):
    store = root / "interrupted"
    result = subprocess.run([root / "patched", "before", store], cwd=root, timeout=60)
    if result.returncode != 78 or (store / "CURRENT").exists():
        raise RuntimeError("expected interruption before first manifest sync and publication")
    if not any(store.glob("*.log")):
        raise RuntimeError("missing write-ahead log before first manifest sync")
    manifest, = store.glob("MANIFEST-*")
    data = manifest.read_bytes()
    # WriteSnapshot and the initial log number each occupy a FULL record.
    end = 0
    for _ in range(2):
        start = end
        if start + 7 > len(data) or data[start + 6] != 1:
            raise RuntimeError("expected unfragmented manifest record")
        end = start + 7 + int.from_bytes(data[start + 4:start + 6], "little")
        if end <= start + 7 or end > len(data):
            raise RuntimeError("invalid manifest record size")
    if end != len(data):
        raise RuntimeError("unexpected data after initial log number")

    def recover(contents):
        for writer, reader in (("stock", "patched"), ("patched", "stock")):
            with tempfile.TemporaryDirectory(dir=root) as work:
                copy = shutil.copytree(store, Path(work) / "db")
                (copy / manifest.name).write_bytes(contents)
                # With no CURRENT and a leftover WAL, both libraries must use
                # normal creation and replay before acknowledging a new write.
                for variant, action in ((writer, "stock"), (reader, "read")):
                    subprocess.run([root / variant, action, copy], cwd=root, check=True,
                                   stdout=subprocess.DEVNULL, timeout=10)

    for cut in range(start, end + 1):
        recover(data[:cut])
    recover(data[:-1] + bytes([data[-1] ^ 1]))
    print("PASS unpublished manifest,", end - start + 1,
          "prefixes and a damaged final record recovered in both directions")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "stock", "patched"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()

        def run(*cmd):
            subprocess.run(cmd, check=True, cwd=root, timeout=60)

        for name in ("stock", "patched"):
            run("c++", "-std=c++20", "-fno-rtti", "-Wall", "-Wextra", "-Werror", "-pthread",
                "-I", args.aosp.resolve() / "external/leveldb/include",
                Path(__file__).resolve().with_name("manifest.cpp"),
                getattr(args, name).resolve(), "-o", name)
        run("./patched", "initial", "pristine")
        run("./stock", "stock", "reference")
        for filename in ("CURRENT", "MANIFEST-000002"):
            if (root / "reference" / filename).read_bytes() != (root / "pristine" / filename).read_bytes():
                raise RuntimeError("initial metadata differs from stock " + filename)
        run("./stock", "read", "pristine")
        run("./patched", "read", "pristine")
        unknown = root / "nonempty" / "unrelated"
        unknown.parent.mkdir()
        unknown.write_bytes(b"keep")
        run("./patched", "stock", "nonempty")
        run("./stock", "read", "nonempty")
        if unknown.read_bytes() != b"keep":
            raise RuntimeError("unrelated file modified")
        for failure in ("sync-error", "rename-error"):
            run("./patched", failure, failure)
            if (root / failure / "CURRENT").exists():
                raise RuntimeError("published after " + failure)
            run("./patched", "stock", failure)
            run("./stock", "read", failure)
        # A nonempty WAL cannot be discarded even if CURRENT vanished.
        run("./stock", "stock", "replay")
        (root / "replay" / "CURRENT").unlink()
        run("./patched", "replay", "replay")
        run("./stock", "read", "replay")
        interrupted_creation(root)
        print("PASS single initial manifest, cross-version reads and nonempty fallback")


if __name__ == "__main__":
    main()
