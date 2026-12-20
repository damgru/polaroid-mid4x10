"""Static checks for the Polaroid Android 17 UDC framework patch and VM isolation."""
import io
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

from check_stock import require


SERVER = b"Lcom/android/server/SystemServer;"
SERVICE = b"Lcom/android/server/usb/UsbService;"
MANAGER = b"Lcom/android/server/usb/UsbDeviceManager;"
SIGNATURE = b".hasUdcDevice:(Landroid/content/Context;)Z"


def calls(lines):
    """Match actual dexdump instruction rows, not string pool or method declarations."""
    owner = method = None
    for line in lines:
        if line.startswith(b"  Class descriptor"):
            owner = line.partition(b"'")[2].partition(b"'")[0]
            method = None
        elif line.startswith(b"      name "):
            method = line.partition(b"'")[2].partition(b"'")[0]
        elif b"|" in line and (b"invoke-" in line or b"const-string" in line):
            insn = line.partition(b"|")[2].partition(b" //")[0].strip()
            if re.match(rb"^[0-9a-f]+: invoke-static(?:/range)? ", insn):
                for target in (SERVICE, MANAGER):
                    if insn.endswith(b", " + target + SIGNATURE):
                        yield owner, method, target
            if (owner, method) == (MANAGER, b"hasUdcDevice"):
                if re.match(rb"^[0-9a-f]+: invoke-virtual(?:/range)? ", insn) and insn.endswith(
                        b", Ljava/io/File;.canRead:()Z"):
                    yield owner, method, b"readable"
                if re.match(rb"^[0-9a-f]+: const-string(?:/jumbo)? ", insn):
                    for literal in (b"sys.usb.controller", b"/sys/class/udc/", b"/state"):
                        if insn.endswith(b', "' + literal + b'"'):
                            yield owner, method, literal


def check_calls(found):
    expected = [(SERVER, b"startOtherServices", SERVICE),
                (SERVICE, b"<init>", SERVICE), (SERVICE, b"hasUdcDevice", MANAGER)]
    expected.extend((MANAGER, b"hasUdcDevice", key)
                    for key in (b"sys.usb.controller", b"/sys/class/udc/", b"/state", b"readable"))
    for entry in expected:
        require(found.count(entry) == 1, f"Missing or repeated UDC instruction {entry!r}")


def check_policy(fs, variant):
    rules = fs.contents("/system/vendor/etc/selinux/vendor_sepolicy.cil").splitlines()
    for controller in ("10180000.usb", "dummy_udc.0"):
        path = f"/devices/platform/{controller}/udc/{controller}/state"
        label = f'(genfscon sysfs "{path}" (u object_r sysfs_udc ((s0) (s0))))'.encode()
        if controller == "dummy_udc.0" and variant == "tablet":
            require(not any(b"dummy_udc" in row for row in rules), "VM controller in tablet policy")
        else:
            require(rules.count(label) == 1, f"Expected UDC label for {controller}")
    if variant == "tablet":
        for path in ("etc/mid4x10-disposable-vm", "etc/init/mid4x10-vm-check.rc", "etc/mid4x10-vm-check.sh"):
            require(not fs.read("stat", "/system/" + path), "Disposable USB test in tablet image")


def audit_usb_framework(fs, variant, dexdump):
    require(variant in ("tablet", "vm"), "Expected tablet or VM variant")
    check_policy(fs, variant)
    jar = fs.contents("/system/framework/services.jar", limit=64 << 20)
    found = []
    with zipfile.ZipFile(io.BytesIO(jar)) as archive, tempfile.TemporaryDirectory() as tmp:
        entries = [e for e in archive.infolist() if re.fullmatch(r"classes[0-9]*\.dex", e.filename)]
        require(len({e.filename for e in entries}) == len(entries) and
                0 < sum(e.file_size for e in entries) <= 128 << 20, "Invalid services DEX inventory")
        for entry in entries:
            data = archive.read(entry)
            if b"hasUdcDevice" not in data:
                continue
            dex = Path(tmp) / entry.filename
            dex.write_bytes(data)
            with subprocess.Popen([dexdump, "-d", dex], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as proc:
                found.extend(calls(proc.stdout))
                require(proc.wait() == 0, "Failed to decode Android services")
    check_calls(found)
    print("Verified both UDC startup calls, state path and controller labels")
