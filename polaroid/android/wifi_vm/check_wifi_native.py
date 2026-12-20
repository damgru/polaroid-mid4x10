"""Test AOSP 17 Wi-Fi interface selection on a host JVM, without opening any radio."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = Path("service/java/com/android/server/wifi/WifiNative.java")


def check(aosp, tmp):
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    rc = (HERE / "mid4x10-vm-wifi-iface.rc").read_text().splitlines()
    if rc != ["on early-init", "    export MID4X10_VM_WIFI_IFACE wlan0"]:
        raise ValueError("unexpected VM interface override")
    _, key, value = rc[1].split()
    target = tmp / SOURCE
    target.parent.mkdir(parents=True)
    shutil.copyfile(aosp / "packages/modules/Wifi" / SOURCE, target)
    options = ["-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC", "-XX:-UsePerfData",
               f"-Djava.io.tmpdir={tmp}", "-Xmx192m"]
    for patched in (False, True):
        if patched:
            subprocess.run(["git", "apply", "--unidiff-zero", "--whitespace=error-all",
                            HERE / "wifi-native-vm.patch"], cwd=tmp, check=True)
        code = target.read_text()
        start = code.index("    private String handleIfaceCreationWhenVendorHalNotSupported(")
        end = code.index("    private String createP2pIfaceFromHalOrGetNameFromProperty(", start)
        methods = code[start:end]
        if methods.count("private String ") != 3:
            raise ValueError("review AOSP interface creation methods")
        probe = (HERE / "Probe.java.in").read_text().replace("    // REAL_METHODS", methods)
        (tmp / "Probe.java").write_text(probe)
        subprocess.run([jdk / "javac", *["-J" + arg for arg in options], "-proc:none",
                        "-Xlint:all", "-Werror", "Probe.java"], cwd=tmp, check=True, timeout=30)
        for setting in (None, "", "wlan1", "WLAN0", value):
            expected = str(patched and setting == value).lower()
            subprocess.run([jdk / "java", *options, "-cp", ".", "Probe", expected],
                           env={} if setting is None else {key: setting}, cwd=tmp, check=True, timeout=30)
    print("80 STA/AP sequences passed using the three AOSP methods with simulated services.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as work:
        check(parser.parse_args().aosp.resolve(), Path(work))
