"""Check the CP2A ARM guest's services.jar and its system_server preopt dependencies."""
import argparse
import io
from pathlib import Path
import re
import struct
import tempfile
import zipfile

from android.build_apex_preopt import BOOT, apks, read_ext4, tag
from audit_image import Ext4
from check_finalizer_image import boot_key
from check_stock import require
from image_boot import raw_system


JAR = "/system/framework/services.jar"
OAT = "/system/framework/oat/arm/"
SERVICES = {
    "adservices": "adservices sdksandbox", "appsearch": "appsearch", "art": "art",
    "bt": "bluetooth", "configinfrastructure": "configinfrastructure",
    "crashrecovery": "crashrecovery", "devicelock": "devicelock", "healthfitness": "healthfitness",
    "media": "media-s", "npumanager": "npumanager", "ondevicepersonalization": "ondevicepersonalization",
    "os.statsd": "statsd", "permission": "permission", "profiling": "anomaly-detector profiling",
    "rkpd": "rkp", "scheduling": "scheduling", "telephonycore": "telecom",
    "tethering": "connectivity", "uprobestats": "uprobestats-bridge", "uwb": "ranging uwb",
    "virt": "virtualization", "wifi": "wifi",
}
PROFILED = {"services", "service-appsearch", "service-telecom", "service-connectivity"}
# service-art carries an image even with the verify compiler filter.
IMAGE_JARS = PROFILED | {"service-art"}


def verify(location, jar, odex, vdex, art, boot, parent=None):
    """Match the ZIP location checksums and the corresponding ART 119 records."""
    header = b"oat\n275\0"
    pos = odex.find(header)
    require(odex.startswith(b"\x7fELF\x01\x01") and odex[16:20] == b"\x03\0\x28\0"
            and odex.count(header) == 1 and len(odex) >= pos + 24, "invalid ARM ODEX")
    isa, count = struct.unpack_from("<II", odex, pos + 16)
    require(isa == 3 and 1 <= count <= 16, "invalid OAT DEX count or ISA")
    require(vdex.startswith(b"vdex027\0") and len(vdex) >= 60 + 4 * count
            and struct.unpack_from("<4I", vdex, 8) == (4, 0, 60, 4 * count), "bad VDEX table")
    require(tag(odex, "bootclasspath-checksums") == boot, "different boot image")
    profiled = Path(location).stem in PROFILED
    require(tag(odex, "compiler-filter") == ("speed-profile" if profiled else "verify")
            and tag(odex, "compilation-reason") == "prebuilt", "wrong preopt profile")
    if Path(location).stem in IMAGE_JARS:
        require(art.startswith(b"art\n119\0") and art[28:32] == odex[pos + 8:pos + 12],
                "stale ART image")
    if parent is not None:
        context = tag(odex, "classpath")
        matches = re.findall(r"(?:\[|:)/system/framework/services[.]jar\*([0-9]+)(?=[:\]])", context)
        require(matches == [str(parent)] and context.count(JAR) == 1, "stale services.jar context")
    value = 1
    with zipfile.ZipFile(io.BytesIO(jar)) as archive:
        names = ["classes.dex"] + [f"classes{i}.dex" for i in range(2, count + 1)]
        require(sorted(n for n in archive.namelist() if re.fullmatch(r"classes\d*\.dex", n))
                == sorted(names), "unexpected JAR DEX set")
        for i, name in enumerate(names):
            entry = archive.getinfo(name)
            require(32 <= entry.file_size <= 64 << 20, "bad DEX size")
            dex = archive.read(entry)
            crc = struct.pack("<I", entry.CRC)
            path = (location + ("!" + name if i else "")).encode()
            record = struct.pack("<I", len(path)) + path + dex[:8] + crc + dex[12:32]
            require(dex.startswith(b"dex\n") and odex.count(record) == 1, "stale ODEX " + location)
            require(vdex[60 + 4 * i:64 + 4 * i] == crc, "stale VDEX " + location)
            value ^= entry.CRC
    return value


def check(image):
    fs = Ext4(image)
    boot = boot_key([read_ext4(image, "/system/framework/arm/" + name) for name in BOOT])

    def inspect(location, jar, stem, parent=None):
        def read(suffix):
            return read_ext4(image, OAT + stem + suffix)
        art = read(".art") if Path(location).stem in IMAGE_JARS else b""
        return verify(location, jar, read(".odex"), read(".vdex"), art, boot, parent)

    parent = inspect(JAR, read_ext4(image, JAR), "services")
    paths = set()
    for module, names in SERVICES.items():
        apex = "com.android." + module
        locations = [f"/apex/{apex}/javalib/service-{name}.jar" for name in names.split()]
        for location, jar in apks(read_ext4(image, "/system/apex/" + apex + ".apex"), locations).items():
            stem = location[1:].replace("/", "@") + "@classes"
            inspect(location, jar, stem, parent)
            paths.add(stem + ".odex")
    listed = {row.split("/")[5] for row in fs.read("ls -p", OAT.rstrip("/")).decode().splitlines()
              if "@javalib@" in row and ".odex/" in row}
    require(paths == listed and len(paths) == 25, "unexpected system server service set")
    return parent


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        check(raw_system(args.image, Path(work)))
    print("PASS services.jar and 25 ARM service preopt references")
