"""Exercise the VM-only in-process seeder with pending Android socket clients."""
import argparse
from pathlib import Path
import tempfile

if __package__:
    from . import seeder_smoke as seeder
else:
    import seeder_smoke as seeder


def check_log(log):
    if any(x in log for x in (b"queue failed", b"Android child failed", b"Kernel panic",
                              b"Hanging forever", b"panicked at", b"launch terminated")):
        raise ValueError("ARM seeder queue failed")
    reseed = b"jent-init reseeded after 256 requests"
    events = (b"binderfs protocol 8 x3 ready", b"queue pending before exec=16",
              b"jent-init conditioned 192 bytes", b"queue startup complete=16",
              reseed, reseed, b"queue complete=513 bytes=496 EOF each",
              b"Android child exited cleanly", b"reboot: Restarting system")
    reports = [line for line in log.splitlines() if line.startswith((b"queue ", b"jent-init "))]
    if reports != list(events[1:-2]):
        raise ValueError("Unexpected queue report")
    offset = 0
    for event in events:
        pos = log.find(event, offset)
        if pos < 0 or log.count(event) != events.count(event):
            raise ValueError(f"Missing, duplicate or out of order: {event!r}")
        offset = pos + len(event)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "kernel", "probe"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    system = args.product.resolve() / "system"
    seeder.check_services((system / "etc/init/prng_seeder.rc").read_text(), seeder.RC.read_text())
    candidate = args.probe.read_bytes()
    if not candidate.startswith(b"\x7fELF\x01\x01") or b"jent-init conditioned 192 bytes" not in candidate:
        raise ValueError("expected private ARM jitter diagnostic")
    extra = [(name, mode, candidate if name == "system/bin/prng_seeder" else data)
             for name, mode, data in seeder.guest_files(system, None)]
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / "bin").mkdir()
        (root / "lib").symlink_to(system / "lib")
        seeder.compile_probe(root, args.aosp.resolve(), "probe", "seeder_queue.c", ["-Wall", "-Werror"])
        extra.append(("system/bin/probe", 0o100755, (root / "bin/probe").read_bytes()))
    image = seeder.build(thumb=True, extra=extra, first_stage=True)
    log = seeder.run_guest(args.kernel, image, 1024, timeout=90)
    check_log(log)
    print("PASS 16 queued before exec, 513 replies with EOF across two reseeds")


if __name__ == "__main__":
    main()
