"""Install a trusted, locally built SystemUI on a throwaway priority VM image."""
import hashlib
from pathlib import Path
import re
import subprocess

from audit_image import Ext4
from check_finalizer_image import member
from check_stock import read_local, require
from check_systemui_art import APK, OAT, VDEX, check, rebuild

SOURCE = "6f57edb844b760edeba449dd2a1b8f9846e73f2b06a5630ba36a43a9a6bb6cc5"
PRIORITY_ODEX = "2260135f0f2875065270e0f0f72dc84c4d62696159b68ebafe094bd01354fa82"
SHARED_SHELL = (
    "63d355edbdf4ac4ce13a0cc9c695823eab0b3987144e14ac8ef19d85101fca7f",
    "197a897a62bc7e4509051bd29a33972b5ae52bd498a5fb7fdc57b03a67aa53a6",
)
LABEL = b"u:object_r:system_file:s0\0"


def certificate(signer, apk):
    output = subprocess.check_output(["java", "-jar", signer, "verify", "--print-certs", apk],
                                     stderr=subprocess.PIPE, timeout=90)
    digests = re.findall(rb"^Signer #(\d+) certificate SHA-256 digest: ([0-9a-f]{64})$", output, re.M)
    require(len(digests) == 1 and digests[0][0] == b"1", "expected one SystemUI signer")
    return digests[0][1]


def metadata(fs, path):
    info = fs.read("stat", path)
    require(fs.label(path) == LABEL and re.search(rb"Type: regular\s+Mode:\s+0644\b", info)
            and re.search(rb"User:\s+0\s+Group:\s+0\b", info), "wrong SystemUI metadata " + path)


def stage(work, tmp, product, candidate, signer):
    """Called only on the unshared private copy before e2fsck and publication."""
    fs = Ext4(work)
    original = fs.contents(APK, limit=64 << 20)
    ref = fs.contents(OAT, limit=16 << 20)
    pair = hashlib.sha256(original).hexdigest(), hashlib.sha256(ref).hexdigest()
    require(pair in ((SOURCE, PRIORITY_ODEX), SHARED_SHELL), "expected priority VM SystemUI")
    check(fs, original)
    for path in (APK, OAT, VDEX):
        metadata(fs, path)
    apk = read_local(candidate, 64 << 20)
    require(apk != original, "unchanged SystemUI APK")
    require(member(apk, "AndroidManifest.xml", 2 << 20) ==
            member(original, "AndroidManifest.xml", 2 << 20), "different SystemUI manifest")
    root = tmp / "ui"
    root.mkdir()
    (root / "original.apk").write_bytes(original)
    (root / "SystemUI.apk").write_bytes(apk)
    require(certificate(signer, root / "original.apk") == certificate(signer, root / "SystemUI.apk"),
            "different SystemUI certificate")
    oat, vdex = rebuild(product, fs, apk, ref)
    files = {APK: apk, OAT: oat, VDEX: vdex}
    (root / "label").write_bytes(LABEL)
    commands = []
    for path, data in files.items():
        name = Path(path).name
        if path != APK:
            (root / name).write_bytes(data)
        commands.extend((f"rm {path}", f"write {name} {path}", f"sif {path} mode 0100644",
                         f"ea_set -f label {path} security.selinux"))
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=root, check=True,
                            input="\n".join(commands) + "\n", text=True, capture_output=True)
    require(not result.stderr.splitlines()[1:], "SystemUI staging failed")
    for path, data in files.items():
        metadata(fs, path)
        require(fs.contents(path, limit=64 << 20) == data, "SystemUI readback mismatch " + path)
    check(fs, apk)
