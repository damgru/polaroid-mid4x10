#!/usr/bin/env python3
"""Exercise the actual startup gates with fake Android dependencies and synthetic UDCs."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


SERVER = Path("services/java/com/android/server/SystemServer.java")
USB = Path("services/usb/java/com/android/server/usb")
FILES = (SERVER, USB / "UsbService.java", USB / "UsbDeviceManager.java")


def method(src, name):
    return re.search(r"^    (?:public |private )?static boolean " + name
                     + r"\(Context context\) \{.*?^    \}", src, re.M | re.S)[0]


def run(aosp):
    patch = Path(__file__).with_name("udc-service.patch")
    framework = aosp / "frameworks/base"
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for file in FILES:
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(framework / file, root / file)
        subprocess.run(["git", "apply", "--whitespace=error-all", patch.resolve()], cwd=root, check=True)
        server, service, device = ((root / file).read_text() for file in FILES)
        start = server.index('t.traceBegin("StartUsbService")')
        first = server[server.rindex("if (", 0, start) + 4:server.rindex(") {", 0, start)]
        create = service.index("mDeviceManager = new UsbDeviceManager(")
        second = service[service.rindex("if (", 0, create) + 4:service.rindex(") {", 0, create)]
        assert "mEnableUdcSysfsUsbStateUpdate = isUdcStateUpdateEnabled(context);" in device
        constants = "\n".join(line for line in device.splitlines()
                              if re.match(r"    private static final (String USB_CONTROLLER_NAME_PROPERTY|"
                                          r"int MIN_SELINUX_GENFS_LABELS_VERSION) =", line))
        code = (Path(__file__).with_name("Gate.java.in").read_text()
                .replace("@FIRST@", first).replace("@SECOND@", second)
                .replace("@PUBLIC@", method(service, "hasUdcDevice"))
                .replace("@CONSTANTS@", constants)
                .replace("@CHECK@", method(device, "hasUdcDevice"))
                .replace("@ENABLED@", method(device, "isUdcStateUpdateEnabled")))
        (root / "Gate.java").write_text(code)
        subprocess.run([jdk / "javac", "-Xlint:all", "-Werror", "Gate.java"], cwd=root, check=True)
        subprocess.run([jdk / "java", "-ea", "Gate"], cwd=root, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    args = parser.parse_args()
    run(args.aosp.resolve())
