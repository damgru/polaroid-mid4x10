#!/usr/bin/env python3
"""Check that panel-trap-kmsg reports each kernel message once, at its own time."""
import pathlib
import subprocess
import tempfile


def main():
    repo = pathlib.Path(__file__).resolve().parents[2]
    script = repo / "br2-external/package/taq102-diag/panel-trap-kmsg"

    def line(at, text):
        return f"[{at:12.6f}] {text}"

    def run(up, buffer, cursor):
        result = subprocess.run(["sh", str(script), up, str(cursor)], input="\n".join(buffer) + "\n",
                                text=True, capture_output=True, timeout=10)
        assert result.returncode == 0 and not result.stderr, result.stderr
        return result.stdout.splitlines()

    with tempfile.TemporaryDirectory(prefix="panel-trap-") as work:
        cursor = pathlib.Path(work) / "cursor"
        buffer = [line(1.5, "dwc2 20080000.usb: new device is high-speed"), line(2, "other")]
        assert run("60.00", buffer, cursor) == [
            "1.500000 kmsg sampled=60.00 dwc2 20080000.usb: new device is high-speed",
            "2.000000 kmsg sampled=60.00 other"]
        assert run("120.00", buffer, cursor) == []
        print("PASS reports a message once, under the time it was logged")

        buffer += [line(130, "dwc2 reset")] + [line(130 + n / 10, f"noise {n}") for n in range(1, 60)]
        seen = run("180.00", buffer, cursor)
        assert seen[0] == "130.000000 kmsg sampled=180.00 dwc2 reset" and len(seen) == 60
        print("PASS keeps a reset followed by 59 other messages")

        buffer = [line(200 + n, f"late {n}") for n in range(3)]
        seen = run("240.00", buffer, cursor)
        assert seen[0] == "200.000000 kmsg-gap sampled=240.00 nothing kept between 135.900000 and 200.000000", seen
        assert len(seen) == 4
        print("PASS says when the buffer may have wrapped")

        buffer += ["continued without a time", "<6>" + line(203, "with a level")]
        assert run("300.00", buffer, cursor) == ["203.000000 kmsg sampled=300.00 with a level"]
        assert run("360.00", buffer + [line(204.25, "last"), "its second line"], cursor) == [
            "204.250000 kmsg sampled=360.00 last", "204.250000 kmsg sampled=360.00 its second line"]
        assert run("360.00", [], cursor) == []
        assert cursor.read_text() == "204.250000\n"
        print("PASS takes lines without a time as part of the one before")

        assert len(run("400.00", buffer, "/dev/null")) == 5
        print("PASS shows everything without a cursor")


if __name__ == "__main__":
    main()
