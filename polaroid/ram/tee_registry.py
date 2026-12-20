"""Install diagnostic AIDL probes on a fresh, disposable ARM guest disk only."""
import re
import subprocess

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


def install(root, aosp, client, compile_probe, *, entropy=False, agreement_probe=False):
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
    compile_probe(system, aosp, CLIENT, "tee_registry.c", [lib])
    if agreement_probe:
        compile_probe(system, aosp, "mid4x10-agreement", "tee_registry.c", ["-DREGISTRY_AGREEMENT", lib])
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
