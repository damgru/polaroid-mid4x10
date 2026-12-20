"""Install diagnostic AIDL probes on a fresh, disposable ARM guest disk only."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

SERVER = "android.hardware.security.keymint-service"
CLIENT = "mid4x10-keymint-client"
MANIFEST = """<manifest version="1.0" type="device" target-level="202604">
    <hal format="aidl">
        <name>android.hardware.security.keymint</name>
        <version>5</version>
        <fqname>IKeyMintDevice/default</fqname>
    </hal>
    <hal format="aidl">
        <name>android.hardware.security.sharedsecret</name>
        <fqname>ISharedSecret/default</fqname>
    </hal>
</manifest>
"""


def install(root, aosp, client, compile_probe, *, entropy=False, agreement_probe=False, vold=False, protector=False, wifi_mac=False):
    if client.name != "libhal_check.so" or client.is_symlink() or not client.is_file():
        raise ValueError("expected private registry-enabled libhal_check.so")
    system = root / "system"
    vendor = root / "vendor"
    for path in (vendor / "bin", vendor / "bin/hw", vendor / "etc/vintf", system / "etc/vintf"):
        path.mkdir()
        path.chmod(0o755)
    (vendor / "etc/vintf/manifest.xml").write_text(MANIFEST)
    (system / "etc/vintf/manifest.xml").write_text('<manifest version="1.0" type="framework" />')
    (vendor / "etc/ueventd.rc").write_text("/dev/tee0 0660 root keystore\n")
    for path in (vendor / "etc/vintf/manifest.xml", system / "etc/vintf/manifest.xml", vendor / "etc/ueventd.rc"):
        path.chmod(0o644)
    with (vendor / "etc/selinux/vendor_file_contexts").open("a") as out:
        out.write("\n/dev/tee0 u:object_r:tee_device:s0\n")
    lib = system / "lib" / client.name
    lib.write_bytes(client.read_bytes())
    lib.chmod(0o644)
    compile_probe(system, aosp, SERVER, "tee_registry.c", ["-DREGISTRY_SERVER", lib])
    (system / "bin" / SERVER).rename(vendor / "bin/hw" / SERVER)
    compile_probe(system, aosp, CLIENT, "tee_registry.c", ["-DREGISTRY_DISCOVER", lib] if vold else [lib])
    if agreement_probe:
        compile_probe(system, aosp, "mid4x10-agreement", "tee_registry.c", ["-DREGISTRY_AGREEMENT", lib])
    if wifi_mac:
        compile_probe(system, aosp, "mid4x10-wifi-mac", "tee_registry.c", ["-DREGISTRY_WIFI_MAC", lib])
    if protector:
        compile_probe(system, aosp, "mid4x10-protector", "tee_registry.c", ["-DREGISTRY_PROTECTOR", lib])
    if entropy:
        compile_probe(system, aosp, "mid4x10-entropy", "tee_registry.c", ["-DREGISTRY_ENTROPY", lib])
    with (system / "etc/init/hw/init.rc").open("a") as rc:
        rc.write(f"""
service vendor.mid4x10-keymint /vendor/bin/hw/{SERVER}
    disabled
    oneshot
    user nobody
    group keystore
    interface aidl android.hardware.security.keymint.IKeyMintDevice/default
    interface aidl android.hardware.security.sharedsecret.ISharedSecret/default

on early-boot
    start vendor.mid4x10-keymint
    exec - keystore keystore -- /system/bin/{CLIENT}
""")
        if agreement_probe:
            rc.write("    exec - keystore keystore -- /system/bin/mid4x10-agreement\n")
        if wifi_mac:
            rc.write("    exec - keystore keystore -- /system/bin/mid4x10-wifi-mac\n")
        if protector:
            rc.write("    exec - keystore keystore -- /system/bin/mid4x10-protector\n")
        if entropy:
            rc.write("    exec - keystore keystore -- /system/bin/mid4x10-entropy\n")


def verify(log):
    ready = log.find(b"MID4X10-manager-ready=true")
    reboot = log.find(b"Received sys.powerctl='reboot'")
    if not 0 <= ready < reboot:
        raise ValueError("missing Android manager or shutdown")
    run = log[ready:reboot]
    server = re.search(rb"started service 'vendor.mid4x10-keymint' has pid (\d+)\n", run)
    client = re.search(rb"started service '(exec \d+ \(/system/bin/mid4x10-keymint-client\))' "
                       rb"has pid (\d+)\n", run)
    if not server or not client or server.start() >= client.start() or server[1] == client[2]:
        raise ValueError("missing independent KeyMint processes")
    exit_marker = b"Service '%s' (pid %s) exited with status 0 " % (client[1], client[2])
    end = run.find(exit_marker, client.end())
    if end < 0:
        raise ValueError("no successful KeyMint lifecycle result")
    for start, pid, role in ((server.end(), server[1], b"9999,sid=u:r:hal_keymint_default:s0"),
                             (client.end(), client[2], b"1017,sid=u:r:keystore:s0")):
        caller = b"servicemanager: Caller(pid=%s,uid=%s) Found android.hardware.security." % (pid, role)
        for name in (b"keymint.IKeyMintDevice", b"sharedsecret.ISharedSecret"):
            if caller + name + b"/default in device VINTF manifest." not in run[start:end]:
                raise ValueError("missing KeyMint or SharedSecret VINTF confirmation")


def install_keystore(root, aosp, product, compile_probe):
    system = root / "system"
    for src, dst in (("etc/init/keystore2.rc", "etc/init/keystore2.rc"),
                     ("etc/selinux/plat_keystore2_key_contexts", "etc/selinux/plat_keystore2_key_contexts"),
                     ("etc/vintf/manifest/android.system.keystore2-service.xml", "etc/vintf/manifest.xml")):
        (system / dst).write_bytes((product / "system" / src).read_bytes())
        (system / dst).chmod(0o644)
    ndk = aosp / "frameworks/native/libs/binder/ndk"
    compile_probe(system, aosp, "mid4x10-keystore-test", "keystore_probe.c",
                  ["-I", ndk / "include_platform", "-I", ndk / "include_ndk",
                   system / "lib/libbinder_ndk.so"])
    with (system / "etc/init/hw/init.rc").open("a") as rc:
        rc.write("""
    mkdir /data/misc 01771 system misc encryption=None
    mkdir /data/misc/keystore 0700 keystore keystore encryption=None
    start keystore2
    exec - shell shell -- /system/bin/mid4x10-keystore-test
""")


def verify_keystore(log):
    before, reboot, after = log.partition(b"Received sys.powerctl='reboot'")
    servers = list(re.finditer(rb"started service 'keystore2' has pid (\d+)\n", before))
    clients = list(re.finditer(rb"started service '(exec \d+ \(/system/bin/mid4x10-keystore-test\))' "
                               rb"has pid (\d+)\n", before))
    if not reboot or len(servers) != 1 or len(clients) != 1 or b"Service 'keystore2' (pid " in before:
        raise ValueError("missing or restarted keystore2 or test client")
    server, client = servers[0], clients[0]
    end = before.find(b"Service '%s' (pid %s) exited with status 0 " % (client[1], client[2]), client.end())
    if not server.end() <= client.start() < end or server[1] == client[2]:
        raise ValueError("missing keystore2 V6 remote security level result")
    for start, pid, role in ((server.end(), server[1], b"1017,sid=u:r:keystore:s0"),
                             (client.end(), client[2], b"2000,sid=u:r:dumpstate:s0")):
        record = (b"servicemanager: Caller(pid=%s,uid=%s) Found android.system.keystore2."
                  b"IKeystoreService/default in framework VINTF manifest." % (pid, role))
        if record not in before[start:end]:
            raise ValueError("missing framework keystore2 VINTF record")
    if b"Service 'keystore2' (pid %s) received SIGTERM" % server[1] not in after:
        raise ValueError("keystore2 did not survive until shutdown")


def verify_probe(log, name):
    before, reboot, _ = log.partition(b"Received sys.powerctl='reboot'")
    clients = list(re.finditer(rb"started service '(exec \d+ \(/system/bin/mid4x10-" + re.escape(name.encode()) + rb"\))' "
                               rb"has pid (\d+)\n", before))
    if not reboot or len(clients) != 1:
        raise ValueError(f"missing or repeated {name} probe")
    client = clients[0]
    marker = b"Service '%s' (pid %s) exited with status 0 " % (client[1], client[2])
    if marker not in before[client.end():]:
        raise ValueError(f"Android KeyMint {name} exchange failed")


def verify_entropy(log):
    verify_probe(log, "entropy")


def verify_agreement(log, firmware, keystore):
    # Keep the producers mutually exclusive. In the keystore2 case the
    # diagnostic caller is not installed and cannot account for the marker.
    if keystore:
        if b"mid4x10-agreement" in log:
            raise ValueError("mixed SharedSecret callers")
        verify_keystore(log)
    else:
        if b"started service 'keystore2'" in log:
            raise ValueError("unexpected keystore2 caller")
        verify_probe(log, "agreement")
    marker = b"I/TA: MID4X10 SharedSecret single-participant check returned"
    if firmware.splitlines().count(marker) != (1 if keystore else 2):
        raise ValueError("unexpected OP-TEE SharedSecret result count")


MODULES = ("com.android.runtime", "com.android.i18n", "com.android.tzdata")


def module_digest(versions):
    # Mirror Maintenance::encode_module_info for this fixed set of three
    # packages. All DER lengths fit in one octet, including the outer SET.
    if set(versions) != set(MODULES):
        raise ValueError("unexpected APEX set")
    def der(tag, value):
        if len(value) >= 128:
            raise ValueError("expected short DER length")
        return bytes([tag, len(value)]) + value

    records = []
    for name in sorted(versions, key=lambda n: (len(n), n)):
        version = versions[name]
        if not 0 < version < 2**63:
            raise ValueError("invalid APEX version")
        number = version.to_bytes(version.bit_length() // 8 + 1, "big")
        records.append(der(0x30, der(4, name.encode()) + der(2, number)))
    return hashlib.sha256(der(0x31, b"".join(records))).digest()


def verified_versions(system, product, aosp):
    deapexer = product.parents[2] / "host/linux-x86/bin/deapexer"
    versions = {}
    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp) / "payload.img"
        for name in MODULES:
            package = system / "apex" / (name + ".apex")
            with zipfile.ZipFile(package) as archive:
                image.write_bytes(archive.read("apex_payload.img"))
            subprocess.run([sys.executable, aosp / "external/avb/avbtool.py", "verify_image",
                            "--image", image], check=True, stdout=subprocess.PIPE)
            info = json.loads(subprocess.check_output([deapexer, "info", package]))
            if info["name"] != name:
                raise ValueError("unexpected APEX name")
            versions[name] = int(info["version"])
    return versions


def install_apex(root, product, aosp, compile_probe, *, vold=False):
    system = root / "system"
    (system / "apex").mkdir()
    (system / "apex").chmod(0o755)
    for name in ("etc/init/apexd.rc", "apex/com.android.tzdata.apex",
                 "apex/com.android.runtime.apex", "apex/com.android.i18n.apex"):
        (system / name).write_bytes((product / "system" / name).read_bytes())
        (system / name).chmod(0o644)
    digest = module_digest(verified_versions(system, product, aosp))
    compile_probe(system, aosp, "mid4x10-modules", "tee_registry.c",
                  ["-DEXPECTED_MODULE_HASH=" + ",".join(map(str, digest)), system / "lib/libhal_check.so"])
    (system / "build.prop").write_text("ro.apex.updatable=true\napexd.config.compressed_apex=false\n")
    (system / "build.prop").chmod(0o644)
    init = system / "etc/init/hw/init.rc"
    init.write_text(init.read_text().replace("    start ueventd", """    start ueventd
    restorecon /metadata
    exec_start apexd-bootstrap
    restorecon /apex/apex-info-list.xml"""))
    if vold:
        for name in ("etc/init/vold.rc", "etc/vintf/manifest/android.system.vold-service.xml"):
            (system / name).parent.mkdir(exist_ok=True)
            (system / name).parent.chmod(0o755)
            (system / name).write_bytes((product / "system" / name).read_bytes())
            (system / name).chmod(0o644)
    with init.open("a") as rc:
        if vold:
            rc.write("""
    mkdir /metadata/vold 0700 root root
    mkdir /data/misc/vold 0700 root root
    start vold
    exec - system system -- /system/bin/vdc keymaster earlyBootEnded
""")
        rc.write("""
    mkdir /metadata/apex 0700 root system
    mkdir /metadata/apex/sessions 0700 root system
    mkdir /metadata/apex/images 0700 root system
    mkdir /metadata/apex/config 0700 root system
    restorecon_recursive /metadata/apex
    mkdir /data/apex 0755 root system encryption=None
    mkdir /data/apex/active 0755 root system
    mkdir /data/apex/backup 0700 root system
    mkdir /data/apex/decompressed 0755 root system
    mkdir /data/apex/images 0755 root system
    mkdir /data/apex/ota_reserved 0700 root system
    start apexd
    wait_for_prop apexd.status activated
    restorecon /apex/apex-info-list.xml
    write /dev/kmsg MID4X10-apex=${apexd.status}
    wait_for_prop keystore.module_hash.sent true
    write /dev/kmsg MID4X10-module-hash=${keystore.module_hash.sent}
    exec - keystore keystore -- /system/bin/mid4x10-modules
""")


def verify_modules(log, firmware):
    # The property alone can also describe the digest of an empty SET.
    # Require the actual mounts, a keystore2 call, and a distinct replay.
    before, reboot, after = log.partition(b"Received sys.powerctl='reboot'")
    bootstrap = before.find(b"apexd-bootstrap: Activated 3 packages.")
    restored = before.find(b"apexd: 3 packages restored.")
    activated = before.find(b"apexd: Marking APEXd as activated")
    read = before.find(b"apexd: getActivePackages received by ApexService")
    sent = before.find(b"MID4X10-module-hash=true\n")
    probe = before.find(b"(/system/bin/mid4x10-modules)")
    if (not reboot or not 0 <= bootstrap < restored < activated < read < sent < probe
            or not activated < before.find(b"MID4X10-apex=activated\n") < sent
            or b"Umounted /dev/block/mmcblk0p4:/metadata " not in after):
        raise ValueError("incomplete APEX activation or module hash handoff")
    for module in MODULES:
        name = re.escape(module.encode())
        if not re.search(rb'apexd: Found "/apex/' + name + rb'@[0-9]+" backed by file /system/apex/'
                         + name + rb'\.apex\n', before[bootstrap:restored]):
            raise ValueError("missing active " + module)
        if b"apexd-unmount-all: Unmounting /system/apex/" + module.encode() + b".apex " not in after:
            raise ValueError("missing APEX unmount for " + module)
    verify_probe(log, "modules")
    if firmware.splitlines().count(b"I/TA: MID4X10 KeyMint accepted MODULE_HASH") != 2:
        raise ValueError("expected initial and repeated module hash acceptance")


def verify_vold(log, firmware):
    before, reboot, after = log.partition(b"Received sys.powerctl='reboot'")
    servers = list(re.finditer(rb"started service 'vold' has pid (\d+)\n", before))
    clients = list(re.finditer(rb"started service '(exec \d+ \(/system/bin/vdc keymaster earlyBootEnded\))' "
                               rb"has pid (\d+)\n", before))
    if (not reboot or len(servers) != 1 or len(clients) != 1 or b"Service 'vold' (pid " in before
            or b"Could not retrieve vold service" in before
            or b"Failed to check if filesystem checkpoints are supported" in before):
        raise ValueError("missing or failed vold service")
    server, client = servers[0], clients[0]
    found = (b"Caller(pid=%s,uid=0,sid=u:r:vold:s0) Found android.system.vold.IVold/default "
             b"in framework VINTF manifest." % server[1])
    finished = b"Service '%s' (pid %s) exited with status 0 " % (client[1], client[2])
    end = before.find(finished, client.end())
    if (not server.start() < client.start() < end < before.find(b"apexd: Marking APEXd as activated")
            or found not in before[server.end():end] or server[1] == client[2]):
        raise ValueError("missing vold registration or earlyBootEnded call")
    # VoldNativeService returns OK even if Keystore::earlyBootEnded fails.
    # Require the state check in a new OP-TEE session before module delivery.
    marker = b"I/TA: MID4X10 KeyMint confirmed early boot ended"
    if (firmware.splitlines().count(marker) != 1 or
            firmware.find(marker) >= firmware.find(b"I/TA: MID4X10 KeyMint accepted MODULE_HASH")):
        raise ValueError("missing unique OP-TEE confirmation of the vold transition")
    abort = after.find(b"Calling /system/bin/vdc volume abort_fuse")
    shutdown = after.find(b"Calling /system/bin/vdc volume shutdown")
    stop = after.find(b"Sending SIGKILL to service 'vold' (pid %s)" % server[1])
    if (not 0 <= abort < shutdown < stop or b"Failed to call '/system/bin/vdc" in after
            or re.search(rb"'/system/bin/vdc volume [^']+' failed", after)):
        raise ValueError("missing orderly vold shutdown requests")
