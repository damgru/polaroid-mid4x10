"""Cross-check stock and modified AOSP LevelDB static libraries on temporary stores."""
import argparse
from pathlib import Path
import subprocess
import tempfile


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
