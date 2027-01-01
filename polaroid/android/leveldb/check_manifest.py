"""Cross-check stock and modified AOSP LevelDB static libraries on temporary stores."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def interrupted_sync(tmp, variant):
    """Model incomplete and damaged writes before the second manifest sync."""
    root = Path(tmp)
    store = root / ("snapshot-" + variant)
    result = subprocess.run(["./" + variant, "snapshot", store], cwd=tmp, timeout=60)
    if result.returncode != 78:
        raise RuntimeError("missed second manifest sync")
    current = (store / "CURRENT").read_text().strip()
    manifests = sorted(store.glob("MANIFEST-*"))
    target = manifests[-1]
    if len(manifests) != (1 if variant == "patched" else 2) or manifests[0].name != current:
        raise RuntimeError("unexpected manifest layout")
    data = target.read_bytes()
    # Both files contain two unfragmented LevelDB log records. Only the
    # patched version appends the second record to the active manifest.
    pos = 0
    for _ in range(2):
        start = pos
        if data[pos + 6] != 1:
            raise RuntimeError("expected full record")
        pos += 7 + int.from_bytes(data[pos + 4:pos + 6], "little")
    if pos != len(data) or pos <= start + 7:
        raise RuntimeError("unexpected record length")

    def reopen(contents, damaged=False):
        for reader in ("stock", "patched"):
            with tempfile.TemporaryDirectory(dir=root) as work:
                copy = shutil.copytree(store, Path(work) / "db")
                (copy / target.name).write_bytes(contents)
                action = "corrupt" if damaged and variant == "patched" else "retry"
                subprocess.run(["./" + reader, action, copy], cwd=tmp, check=True,
                               stdout=subprocess.DEVNULL, timeout=10)

    for cut in range(start, pos + 1):
        reopen(data[:cut])
    reopen(data[:-1] + bytes([data[-1] ^ 1]), damaged=True)
    print(variant, pos - start + 1, "prefixes reopened, damaged final record:",
          "corruption detected" if variant == "patched" else "inactive, recovered")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "stock", "patched"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        def run(*cmd):
            subprocess.run(cmd, check=True, cwd=tmp, timeout=60)

        for name in ("stock", "patched"):
            run("c++", "-std=c++20", "-fno-rtti", "-Wall", "-Wextra", "-Werror", "-pthread",
                "-I", args.aosp.resolve() / "external/leveldb/include",
                Path(__file__).resolve().with_name("manifest.cpp"),
                getattr(args, name).resolve(), "-o", name)
        for variant in ("stock", "patched"):
            interrupted_sync(tmp, variant)
        # A partial append must not prevent reopening the initial empty store.
        interrupted = subprocess.run(["./patched", "partial", "torn"], cwd=tmp, timeout=60)
        if interrupted.returncode != 77:
            raise RuntimeError("did not interrupt after the manifest record header")
        run("./stock", "retry", "torn")
        run("./patched", "read", "torn")
        run("./patched", "fresh", "rollback")
        run("./stock", "read", "rollback")
        for action in ("stock", "fresh", "fallback", "fail"):
            store = "store-" + action
            run("./stock" if action == "stock" else "./patched", action, store)
            if action == "fail":
                run("./stock", "retry", store)
            run("./patched", "read", store)
            run("./stock", "read", store)
        print("PASS fresh creation, append fallback, sync error, retry and cross-version reopen")


if __name__ == "__main__":
    main()
