"""Compile and stage policy changes on disposable Android 17 VM copies."""
import hashlib
import re
import subprocess
import tempfile
from pathlib import Path

from audit_image import audit_policy_inputs
from check_stock import require

PLAT = "/system/etc/selinux/"
VENDOR = "/system/vendor/etc/selinux/"
BINARY = VENDOR + "precompiled_sepolicy"
DIGEST = "plat_sepolicy_and_mapping.sha256"
CAP = b"(policycap memfd_class)"
DUMMY_UDC = b'(genfscon sysfs "/devices/platform/dummy_udc.0/udc/dummy_udc.0/state" (u object_r sysfs_udc ((s0) (s0))))'


def inputs(fs):
    audit_policy_inputs(fs)
    for key in ("plat_sepolicy_vers.txt", "genfs_labels_version.txt"):
        require(fs.contents(VENDOR + key) == b"202604\n", "expected Android 17 policy profile")
    roots = (PLAT, "/system/system_ext/etc/selinux/", "/system/product/etc/selinux/")
    files = [root + name + "_sepolicy.cil" for root, name in zip(roots, ("plat", "system_ext", "product"))]
    files += [PLAT + "plat_sepolicy_genfs_202604.cil", VENDOR + "plat_pub_versioned.cil",
              VENDOR + "vendor_sepolicy.cil", "/system/vendor/odm/etc/selinux/odm_sepolicy.cil"]
    files += [root + "mapping/202604.cil" for root in roots]
    return {path: fs.contents(path, limit=8 << 20) for path in files}


def compile_policy(directory, tools, sources, name):
    args = []
    for index, content in enumerate(sources.values()):
        path = directory / f"part{index}.cil"
        path.write_bytes(content)
        args.append(path)
    output = directory / name
    # Match the product build including neverallow checks.
    subprocess.run([tools / "secilc", "-m", "-M", "true", "-G", "-c", "30",
                    *args, "-o", output, "-f", directory / "contexts"], check=True)
    domains = subprocess.check_output([tools / "sepolicy-analyze", output, "permissive"])
    require(domains.splitlines() == [b"su"], "unexpected userdebug permissive domains")
    return output.read_bytes()


def split_inputs(fs):
    require(not fs.read("stat", BINARY), "expected split policy without precompiled binary")
    require(re.findall(rb"^ro\.build\.type=(.*)$", fs.contents("/system/build.prop"), re.M)
            == [b"userdebug"], "expected userdebug VM")
    sources = inputs(fs)
    require(sources[VENDOR + "vendor_sepolicy.cil"].splitlines().count(DUMMY_UDC) == 1,
            "expected dummy USB controller")
    return sources


def changes(fs, directory, tools, *, split=False):
    sources = split_inputs(fs) if split else inputs(fs)
    plat = PLAT + "plat_sepolicy.cil"
    data = sources[plat]
    require(b"(class memfd_file " in data and data.endswith(b"\n"), "missing memfd class definition")
    original = compile_policy(directory, tools, sources, "original")
    if not split:
        require(original == fs.contents(BINARY, limit=8 << 20), "cannot reproduce the VM policy")
    if CAP in data.splitlines():
        return {}
    sources[plat] = data + CAP + b"\n"
    candidate = compile_policy(directory, tools, sources, "candidate")
    # Check the compiler output, never patch the binary. In this v30
    # policy the capability bitmap starts at byte 48, memfd_class is bit 13.
    require(len(original) == len(candidate) and original[:16] == candidate[:16]
            and int.from_bytes(original[16:20], "little") == 30
            and [(i, a ^ b) for i, (a, b) in enumerate(zip(original, candidate)) if a != b] == [(49, 32)]
            and candidate[49] & 32, "unexpected policy changes")
    digest = hashlib.sha256(sources[plat] + sources[PLAT + "mapping/202604.cil"]).hexdigest().encode() + b"\n"
    updates = {plat: sources[plat], PLAT + DIGEST: digest, BINARY + "." + DIGEST: digest}
    if not split:
        updates[BINARY] = candidate
    return updates


def prepare_policy(work, tmp, product, *, split=False):
    from prepare_vm_copy import software_guest
    from audit_image import Ext4
    fs = Ext4(work) if split else software_guest(work)
    if not split:
        require(re.findall(rb"^ro\.build\.type=(.*)$", fs.contents("/system/build.prop"), re.M)
                == [b"userdebug"], "expected userdebug VM")
    tools = product.resolve().parents[2] / "host/linux-x86/bin"
    with tempfile.TemporaryDirectory(dir=tmp) as folder:
        directory = Path(folder)
        updates = changes(fs, directory, tools, split=split)
        install(work, fs, directory, updates)


def install(work, fs, directory, updates):
    for path, content in updates.items():
        label = fs.label(path)
        require(label and re.search(rb"regular\s+Mode:\s+0644\b", fs.read("stat", path)),
                "unexpected VM policy metadata")
        (directory / "label").write_bytes(label)
        (directory / "payload").write_bytes(content)
        commands = (f"rm {path}\nwrite payload {path}\nsif {path} mode 0100644\n"
                    f"ea_set -f label {path} security.selinux\n")
        result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=directory,
                                input=commands, capture_output=True, text=True, check=True)
        require(not result.stderr.splitlines()[1:] and fs.label(path) == label
                and fs.contents(path, limit=8 << 20) == content, "VM policy readback failed")
    audit_policy_inputs(fs)

def wakeup_changes(fs):
    """Only update a split userdebug policy on the dummy USB desktop."""
    from tee_image import wakeup_guest_policy
    path = VENDOR + "vendor_sepolicy.cil"
    data = split_inputs(fs)[path]
    updated = wakeup_guest_policy(data, power_key=True)
    require(updated != data, "wakeup labels already installed")
    return {path: updated}


def prepare_wakeup(work, tmp):
    from audit_image import Ext4
    fs = Ext4(work)
    updates = wakeup_changes(fs)
    path, = updates

    def metadata():
        info = fs.read("stat", path)
        label = b"u:object_r:vendor_configs_file:s0"
        require(fs.label(path) in (label, label + b"\0")
                and re.search(rb"User:\s+0\s+Group:\s+0\b", info)
                and re.search(rb"Links:\s+1\b", info)
                and re.search(rb"Type: regular\s+Mode:\s+0644\b", info),
                "unexpected vendor CIL metadata")

    metadata()
    with tempfile.TemporaryDirectory(dir=tmp) as folder:
        install(work, fs, Path(folder), updates)
    metadata()
