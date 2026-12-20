"""Verify ARM32 init imports and the vendor, platform and Conscrypt self-tests."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require

CONFIGS = ("system/etc/init/hw/init.boringssl.zygote32.rc", "vendor/etc/boringssl_self_test.zygote32.rc")
SERVICES = ("boringssl_self_test32_vendor", "boringssl_self_test32", "boringssl_self_test_apex32")


def check_files(product):
    for name in CONFIGS:
        path = product / ("system/" + name if name.startswith("vendor/") else name)
        source = path.with_name(path.name.replace("zygote32", "zygote64_32"))
        require(not path.is_symlink() and not source.is_symlink(), "init cannot follow " + name)
        require(read_local(path, 4096) == read_local(source, 4096), "different init actions in " + name)


def check_image(fs):
    """Check the packaged files even when the staging tree is unavailable."""
    for name in CONFIGS:
        vendor = name.startswith("vendor/")
        path = ("/system/" if vendor else "/") + name
        source = path.replace("zygote32", "zygote64_32")
        actions = fs.contents(path, limit=4096)
        require(actions == fs.contents(source, limit=4096), "different packaged actions in " + name)
        label = b"u:object_r:vendor_configs_file:s0" if vendor else b"u:object_r:system_file:s0"
        for item in (path, source):
            require(fs.label(item).removesuffix(b"\0") == label, "unexpected init label on " + item)
        expected = [("early-init", SERVICES[0])] if vendor else [
            ("init", SERVICES[1]), ("property:apexd.status=ready", SERVICES[2])]
        lines = actions.splitlines()
        for event, service in expected:
            trigger = f"on {event} && property:ro.product.cpu.abilist32=*".encode()
            command = f"    exec_start {service}".encode()
            require(lines.count(command) == 1 and lines.index(command) > 0
                    and lines[lines.index(command) - 1] == trigger,
                    "missing or repeated ARM32 action for " + service)


def verify(log):
    pos = 0
    for name in CONFIGS:
        marker = b"init: Parsing file /" + name.encode() + b"..."
        require(log.count(marker) == 1
                and b"Unable to read config file '/" + name.encode() + b"'" not in log,
                "missing or failed init import " + name)
        pos = max(pos, log.index(marker) + len(marker))
    for name in SERVICES:
        service = name.encode()
        starts = list(re.finditer(rb"init: \.\.\. started service '" + service + rb"' has pid ([1-9]\d*)\r?$",
                                  log, re.M))
        exits = list(re.finditer(rb"init: Service '" + service + rb"' \(pid (\d+)\) exited with status 0 waiting ",
                                 log))
        require(len(starts) == len(exits) == 1 and starts[0][1] == exits[0][1]
                and pos <= starts[0].start() < exits[0].start(), "missing or unsuccessful " + name)
        pos = exits[0].end()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--product", type=Path, help="also check staged files under target/product/mid4x10")
    args = parser.parse_args()
    if args.product:
        check_files(args.product)
    verify(read_local(args.console, 64 << 20))
    print("PASS Android ARM32 vendor, system and Conscrypt BoringSSL self-tests")
