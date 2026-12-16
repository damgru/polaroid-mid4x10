#!/usr/bin/env python3
"""Check that taq102-logcap appends, rotates at the cap, and keeps the newest output."""
import pathlib
import subprocess
import tempfile


def main():
    repo = pathlib.Path(__file__).resolve().parents[2]
    logcap = repo / "br2-external/board/taq102/rootfs-overlay/usr/bin/taq102-logcap"
    (repo / "output").mkdir(exist_ok=True)

    def run(log, text, cap="100"):
        result = subprocess.run(["sh", str(logcap), str(log), cap], input=text, text=True,
                                capture_output=True, timeout=10)
        assert result.returncode == 0, result.stderr

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        run(log, "one\ntwo\n")
        run(log, "three\n")
        assert log.read_text() == "one\ntwo\nthree\n" and not log.with_suffix(".log.1").exists()
        print("PASS appends below the cap")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        old = log.with_name("app.log.1")
        lines = [f"desk: {n:04d} flips so far" for n in range(6)]  # 24 bytes each
        run(log, "".join(line + "\n" for line in lines))
        assert old.read_text().splitlines() == lines[:4], old.read_text()
        assert log.read_text().splitlines() == lines[4:]
        print("PASS rotates once the next line would pass the cap")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        lines = [f"desk: {n:06d} flips so far" for n in range(5000)]
        run(log, "".join(line + "\n" for line in lines), cap="4096")
        old = log.with_name("app.log.1")
        assert log.stat().st_size <= 4096 and old.stat().st_size <= 4096
        assert log.read_text().splitlines()[-1] == lines[-1]
        kept = old.read_text().splitlines() + log.read_text().splitlines()
        assert kept == lines[-len(kept):], "rotation lost or reordered recent lines"
        print(f"PASS stays bounded over {len(lines)} lines and keeps the newest {len(kept)}")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        old = log.with_name("app.log.1")
        log.write_text("x" * 500 + "newest\n")
        old.write_text("y" * 500 + "older\n")
        run(log, "")
        assert log.read_text() == "x" * 93 + "newest\n"
        assert old.read_text() == "y" * 94 + "older\n"
        run(log, "after restart\n")
        assert log.read_text() == "after restart\n"
        assert old.read_text() == "x" * 93 + "newest\n"
        assert sorted(path.name for path in log.parent.iterdir()) == ["app.log", "app.log.1"]
        print("PASS trims both oversized logs left by an earlier boot")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        old = log.with_name("app.log.1")
        run(log, "a" * 12 + "\nb\n", cap="10")
        assert old.read_text() + log.read_text() == "a" * 12 + "\nb\n"
        assert log.stat().st_size <= 10 and old.stat().st_size <= 10
        run(log, "c" * 10 + "\n", cap="10")
        assert old.read_text() + log.read_text() == "c" * 10 + "\n"
        line = "".join(chr(97 + n % 26) for n in range(50000))
        run(log, line + "\nend\n", cap="9000")
        assert log.stat().st_size <= 9000 and old.stat().st_size <= 9000
        assert (line + "\nend\n").endswith(old.read_text() + log.read_text())
        print("PASS splits a line longer than the cap without losing its end")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        # A read-only directory: the log can be written but not renamed.
        log.write_text("z" * 90 + "\n")
        log.parent.chmod(0o555)
        try:
            run(log, "first after the failure\nsecond\n")
        finally:
            log.parent.chmod(0o755)
        assert log.read_text() == "first after the failure\nsecond\n"
        print("PASS empties the log when it cannot rotate")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        log.mkdir()
        run(log, "one\ntwo\n" * 1000)
        print("PASS drains its input when the log cannot be written")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        run(log, "  indented \\ back\\slash\nno newline at the end")
        assert log.read_text() == "  indented \\ back\\slash\nno newline at the end\n"
        print("PASS keeps whitespace, backslashes and an unterminated last line")

    with tempfile.TemporaryDirectory(prefix="logcap-", dir=repo / "output") as work:
        log = pathlib.Path(work) / "app.log"
        run(log, "a\n", cap="")
        assert log.read_text() == "a\n"
        print("PASS defaults the cap when none is given")

    print("9 logcap scenarios passed")


if __name__ == "__main__":
    main()
