"""Rebuild the Android 17 software VM policy for Codec2 MessageQueue on Linux 7.3.9."""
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


def changes(fs, directory, tools):
    sources = inputs(fs)
    plat = PLAT + "plat_sepolicy.cil"
    data = sources[plat]
    require(b"(class memfd_file " in data and data.endswith(b"\n"), "missing memfd class definition")
    original = compile_policy(directory, tools, sources, "original")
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
    return {plat: sources[plat], BINARY: candidate, PLAT + DIGEST: digest, BINARY + "." + DIGEST: digest}


def prepare_policy(work, tmp, product):
    from prepare_vm_copy import software_guest
    fs = software_guest(work)
    require(re.findall(rb"^ro\.build\.type=(.*)$", fs.contents("/system/build.prop"), re.M)
            == [b"userdebug"], "expected userdebug VM")
    tools = product.resolve().parents[2] / "host/linux-x86/bin"
    with tempfile.TemporaryDirectory(dir=tmp) as folder:
        directory = Path(folder)
        updates = changes(fs, directory, tools)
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
