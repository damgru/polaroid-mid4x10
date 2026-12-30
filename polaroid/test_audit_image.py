"""Use an unmounted disposable ext4 filesystem to check the image reader."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from audit_image import (
    BASE_BINS, BASE_FILES, BOARD, DRIVERS, HAL_BINS, INSTALL, Ext4, audit, audit_apex_storage,
    audit_fstab, audit_policy_inputs, audit_power, audit_power_queue, audit_supplicant, audit_variant,
)
from ram.sd_card import BOARD as BOARD_DIR


@unittest.skipUnless(shutil.which("debugfs") and shutil.which("mke2fs"), "requires e2fsprogs")
class ImageAuditTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.tmp = Path(work.name)
        self.root = self.tmp / "root"
        self.root.mkdir()
        (self.root / "init").symlink_to("/system/bin/init")
        for name in ("vendor", "product", "system_ext"):
            (self.root / name).symlink_to("/system/" + name)
        for name in BASE_BINS:
            self.put("system/bin/" + name).chmod(0o755)
        for name in BASE_FILES:
            self.put("system/" + name)
        for name in ("runtime", "art", "i18n", "tzdata", "wifi", "bt", "tethering", "media", "media.swcodec"):
            self.put("system/apex/com.android." + name + (".capex" if name == "art" else ".apex"))

    def put(self, path, data=b"fixture"):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        return file

    def power_files(self):
        binary = self.put("system/vendor/bin/hw/android.hardware.power-service.example")
        binary.chmod(0o755)
        self.power_label = b"u:object_r:hal_power_default_exec:s0\0"
        lib = self.put("system/vendor/lib/android.hardware.power-V7-ndk.so")
        rc = self.put("system/vendor/etc/init/power-default.rc", b"""
service vendor.power-default /vendor/bin/hw/android.hardware.power-service.example
    class hal
    user nobody
    group system
""")
        xml = self.put("system/vendor/etc/vintf/manifest/power-default.xml", b"""
<manifest version="1.0" type="device">
    <hal format="aidl">
        <name>android.hardware.power</name>
        <version>7</version>
        <fqname>IPower/default</fqname>
    </hal>
</manifest>""")
        return binary, lib, rc, xml

    def disk(self):
        image = self.tmp / "system.raw"
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-d", self.root, image, "16M"],
                       check=True, stdout=subprocess.PIPE)
        odm = self.root / "system/vendor/odm/etc"
        for path in (*odm.glob("selinux/odm_*"), odm / "passwd", odm / "group"):
            if not path.exists():
                continue
            label = self.tmp / "label"
            label.write_bytes(path.read_bytes() + b"\0")
            subprocess.run(["debugfs", "-w", "-R",
                            f"ea_set -f label /{path.relative_to(self.root)} security.selinux", image],
                           cwd=self.tmp, check=True, capture_output=True)
        for attr, binary in (("power_label", "android.hardware.power-service.example"),
                             ("wifi_label", "wpa_supplicant")):
            if not getattr(self, attr, None):
                continue
            (self.tmp / "label").write_bytes(getattr(self, attr))
            path = "/system/vendor/bin/hw/" + binary
            subprocess.run(["debugfs", "-w", "-R", f"ea_set -f label {path} security.selinux", image],
                           cwd=self.tmp, check=True, capture_output=True)
        if (self.root / "metadata").is_dir():
            (self.tmp / "label").write_bytes(b"u:object_r:metadata_file:s0\0")
            subprocess.run(["debugfs", "-w", "-R", "ea_set -f label /metadata security.selinux", image],
                           cwd=self.tmp, check=True, capture_output=True)
        return Ext4(image)

    def test_policy_inputs(self):
        vendor = "system/vendor/etc/selinux/"
        version = self.put(vendor + "plat_sepolicy_vers.txt", b"202604\n")
        odm = self.put("system/vendor/odm/etc/selinux/odm_sepolicy.cil", b"\n")
        for name in ("plat", "system_ext", "product"):
            root = "system/" + ("" if name == "plat" else name + "/") + "etc/selinux/"
            cil = b"(type example)\n" * 75000 if name == "plat" else b"\n"
            self.put(root + name + "_sepolicy.cil", cil)
            mapping = self.put(root + "mapping/202604.cil", b"\n")
            digest = hashlib.sha256(cil + b"\n").hexdigest().encode() + b"\n"
            recorded = name + "_sepolicy_and_mapping.sha256"
            self.put(root + recorded, digest)
            pair = self.put(vendor + "precompiled_sepolicy." + recorded, digest)
        audit_policy_inputs(self.disk())
        for path, replacement, reason in ((mapping, b"(", "policy input mismatch"),
                                          (pair, b"0" * 64 + b"\n", "precompiled policy"),
                                          (odm, b"(", "ODM policy"),
                                          (version, b"../etc\n", "policy version")):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(replacement)
                with self.assertRaisesRegex(ValueError, reason):
                    audit_policy_inputs(self.disk())
                path.write_bytes(original)

    def test_power_queue_policy(self):
        rules = b"""(type hal_power_default_tmpfs)
(typetransition hal_power_default tmpfs_202604 file hal_power_default_tmpfs)
(allow hal_power_default hal_power_default_tmpfs (file (read write getattr map)))
(allow system_server_202604 hal_power_default_tmpfs (file (read write)))
"""
        policy = self.put("system/vendor/etc/selinux/vendor_sepolicy.cil", rules)
        audit_power_queue(self.disk())
        for line in rules.splitlines():
            policy.write_bytes(rules.replace(line, b""))
            with self.assertRaisesRegex(ValueError, "IPower queue"):
                audit_power_queue(self.disk())

    def test_power_service(self):
        binary, lib, rc, xml = self.power_files()
        audit_power(self.disk())
        binary.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "not executable"):
            audit_power(self.disk())
        binary.chmod(0o755)
        correct = self.power_label
        for label in (None, b"u:object_r:vendor_file:s0\0"):
            self.power_label = label
            with self.assertRaisesRegex(ValueError, "Power HAL executable label"):
                audit_power(self.disk())
        self.power_label = correct
        init, fragment = rc.read_bytes(), xml.read_bytes()
        for bad in (init.replace(b"power-default", b"other"), init.replace(b"/vendor/bin/", b"/system/bin/"),
                    init + b"    disabled\n", init.replace(b"class hal", b"class late_start")):
            rc.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, "Power HAL init"):
                audit_power(self.disk())
        rc.write_bytes(init)
        for old, new in ((b"device", b"framework"), (b"aidl", b"hidl"), (b"7", b"6"),
                         (b"power", b"power.stats"), (b"IPower/default", b"IPower/other"),
                         (b"</hal>", b"<fqname>IPower/default</fqname></hal>"), (b"</manifest>", b"")):
            xml.write_bytes(fragment.replace(old, new))
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, "IPower|VINTF XML"):
                audit_power(self.disk())
        xml.write_bytes(fragment)
        lib.unlink()
        with self.assertRaisesRegex(ValueError, "power-V7-ndk"):
            audit_power(self.disk())

    def test_fstab_selection(self):
        for variant, name, wrong in (("tablet", "fstab.mid4x10", "vm"), ("vm", "fstab.mid4x10.vm", "tablet")):
            self.put("system/etc/fstab.mid4x10", (BOARD_DIR / name).read_bytes())
            fs = self.disk()
            audit_fstab(fs)
            audit_fstab(fs, variant)
            with self.assertRaisesRegex(ValueError, "stale copy"):
                audit_fstab(fs, wrong)
        for prefix in ("system/vendor", "system/vendor/odm"):
            shadow = self.put(prefix + "/etc/fstab.mid4x10")
            with self.assertRaisesRegex(ValueError, "shadowed"):
                audit_fstab(self.disk())
            shadow.unlink()

    def test_adb_host_authorization(self):
        secure = b"ro.adb.secure=1\n"
        prop = self.put("system/build.prop", secure)
        self.put("system/vendor/apex/com.android.hardware.audio.apex")
        self.put("system/etc/fstab.mid4x10", (BOARD_DIR / "fstab.mid4x10").read_bytes())
        audit_variant(self.disk(), "tablet", adb_auth=True)
        for bad in (b"ro.secure=1\n", b"ro.adb.secure=0\n", b"ro.adb.secure?=1\n", secure * 2):
            prop.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, "ro.adb.secure"):
                audit_variant(self.disk(), "tablet", adb_auth=True)
        prop.write_bytes(secure)
        self.put("system/vendor/build.prop", b"ro.adb.secure=0\n")
        with self.assertRaisesRegex(ValueError, "ro.adb.secure"):
            audit_variant(self.disk(), "tablet", adb_auth=True)

    def test_codec2_selection(self):
        self.put("system/build.prop", b"ro.build.version.sdk=37\n")
        self.put("system/vendor/apex/com.android.hardware.audio.apex")
        self.put("system/etc/fstab.mid4x10", (BOARD_DIR / "fstab.mid4x10").read_bytes())
        selector = b"media.c2.hal.selection=aidl\n"
        vendor = self.put("system/vendor/build.prop", selector)
        audit_variant(self.disk(), "tablet", codec2_aidl=True)
        for value in (b"", selector * 2, selector.replace(b"aidl", b"hidl")):
            vendor.write_bytes(value or b"ro.vendor.build.version.sdk=37\n")
            with self.assertRaisesRegex(ValueError, "Codec2"):
                audit_variant(self.disk(), "tablet", codec2_aidl=True)
        vendor.write_bytes(selector)
        self.put("system/product/etc/build.prop", selector)
        with self.assertRaisesRegex(ValueError, "Codec2"):
            audit_variant(self.disk(), "tablet", codec2_aidl=True)

    def test_variant_isolation(self):
        prop = self.put("system/build.prop", b"ro.build.version.sdk=37\n")
        self.put("system/vendor/apex/com.android.hardware.audio.apex")
        fstab = self.put("system/etc/fstab.mid4x10", (BOARD_DIR / "fstab.mid4x10").read_bytes())
        audit_variant(self.disk(), "tablet")
        hwui = self.put("system/lib/libhwui.so", b"\x7fELF\x00MidRenderDelete\x00")
        with self.assertRaisesRegex(ValueError, "VM RenderProxy timing probe"):
            audit_variant(self.disk(), "tablet")
        hwui.write_bytes(b"\x7fELF\x00MidRenderRetire\x00")
        with self.assertRaisesRegex(ValueError, "VM RenderProxy retirement"):
            audit_variant(self.disk(), "tablet")
        hwui.write_bytes(b"\x7fELF\x00RenderProxy\x00")
        audit_variant(self.disk(), "tablet")
        runtime = self.put("system/lib/libandroid_runtime.so", b"\x7fELF\x00ApkAssetsTime\x00")
        with self.assertRaisesRegex(ValueError, "VM ApkAssets timing probe"):
            audit_variant(self.disk(), "tablet")
        runtime.write_bytes(b"\x7fELF\x00AssetManagerTime\x00")
        with self.assertRaisesRegex(ValueError, "VM AssetManager timing probe"):
            audit_variant(self.disk(), "tablet")
        runtime.write_bytes(b"\x7fELF\x00MID4X10-quota-dir \x00")
        with self.assertRaisesRegex(ValueError, "VM project ID probe"):
            audit_variant(self.disk(), "tablet")
        runtime.write_bytes(b"\x7fELF\x00ApkAssets\x00AssetManager\x00")
        audit_variant(self.disk(), "tablet")
        config = self.put("system/etc/init/mid4x10-vm-minigbm.rc",
                          (BOARD_DIR / "mid4x10-vm-minigbm.rc").read_bytes())
        with self.assertRaisesRegex(ValueError, "VM minigbm"):
            audit_variant(self.disk(), "tablet")
        config.unlink()
        for name in ("android.hardware.security.keymint-service",
                     "android.hardware.security.keymint-service.nonsecure",
                     "android.hardware.gatekeeper-service.nonsecure"):
            service = self.put("system/vendor/bin/hw/" + name)
            with self.assertRaisesRegex(ValueError, "standalone reference"):
                audit_variant(self.disk(), "tablet")
            service.unlink()
        for name in ("gatekeeper.nonsecure", "keymint.rust_nonsecure"):
            self.put(f"system/vendor/apex/com.android.hardware.{name}.apex")
            with self.assertRaisesRegex(ValueError, "reference HAL"):
                audit_variant(self.disk(), "tablet")
        with self.assertRaisesRegex(ValueError, "timeout"):
            audit_variant(self.disk(), "vm")
        prop.write_bytes(b"ro.hw_timeout_multiplier=50\n")
        with self.assertRaisesRegex(ValueError, "shader cache"):
            audit_variant(self.disk(), "vm")
        prop.write_bytes(b"ro.hw_timeout_multiplier=50\nservice.sf.prime_shader_cache=0\n")
        with self.assertRaisesRegex(ValueError, "fstab.mid4x10"):
            audit_variant(self.disk(), "vm")
        fstab.write_bytes((BOARD_DIR / "fstab.mid4x10.vm").read_bytes())
        rules = (BOARD_DIR / "sepolicy/vm/genfs_contexts").read_text().splitlines()
        labels = [f'(genfscon sysfs "{line.split()[2]}" (u object_r sysfs_wakeup ((s0) (s0))))'
                  for line in rules if line.endswith(" u:object_r:sysfs_wakeup:s0")]
        policy = self.put("system/vendor/etc/selinux/vendor_sepolicy.cil", labels[0].encode())
        with self.assertRaisesRegex(ValueError, "VM wakeup label"):
            audit_variant(self.disk(), "vm")
        policy.write_bytes("\n".join(labels).encode())
        audit_variant(self.disk(), "vm")
        config.write_bytes((BOARD_DIR / "mid4x10-vm-minigbm.rc").read_bytes())
        audit_variant(self.disk(), "vm")
        config.write_bytes(b"on early-init\n    export vendor.minigbm.debug log_bos\n")
        with self.assertRaisesRegex(ValueError, "VM minigbm"):
            audit_variant(self.disk(), "vm")
        config.unlink()
        extra = self.put("system/product/etc/build.prop", b"ro.hw_timeout_multiplier=1\n")
        with self.assertRaisesRegex(ValueError, "timeout"):
            audit_variant(self.disk(), "vm")
        extra.write_bytes(b"service.sf.prime_shader_cache=0\n")
        with self.assertRaisesRegex(ValueError, "shader cache"):
            audit_variant(self.disk(), "vm")
        extra.unlink()
        self.put("system/product/apex/com.android.hardware.gatekeeper.nonsecure.capex")
        with self.assertRaisesRegex(ValueError, "reference HAL"):
            audit_variant(self.disk(), "vm")

    def test_base_and_board(self):
        fs = self.disk()
        audit(fs)
        with self.assertRaisesRegex(ValueError, "manifest.xml"):
            audit(fs, self.tmp)
        self.put("system/vendor/etc/vintf/manifest.xml",
                 b'<manifest type="device" target-level="202604"><sepolicy><version>202604</version></sepolicy></manifest>')
        with self.assertRaisesRegex(ValueError, "wrong SELinux label"):
            audit(self.disk(), self.tmp)
        for line in (BOARD_DIR / "sepolicy/vendor/file_contexts").read_text().splitlines():
            if line.startswith("/system/vendor/odm/etc/selinux/"):
                path, label = line.split()
                self.put(path[1:].replace(r"\.", "."), label.encode())
        for name in ("passwd", "group"):
            path = "/system/vendor/odm/etc/" + name
            file = self.put(path[1:], b"u:object_r:vendor_file:s0")
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "wrong SELinux label on " + path):
                audit(self.disk(), self.tmp)
            file.write_bytes(b"u:object_r:vendor_configs_file:s0")
        contexts = self.put("system/vendor/etc/selinux/vendor_file_contexts",
                            b"/dev/block/zram0 u:object_r:ram_device:s0\n")
        with self.assertRaisesRegex(ValueError, "zram0 label"):
            audit(self.disk(), self.tmp)
        labels = (BOARD_DIR / "sepolicy/vendor/file_contexts").read_bytes()
        contexts.write_bytes(b"\n".join(line for line in labels.splitlines()
                                        if not line.startswith(b"/dev/dri ")))
        with self.assertRaisesRegex(ValueError, "dri label"):
            audit(self.disk(), self.tmp)
        for node in ("card0", "card1", "renderD128"):
            with self.subTest(node=node), self.assertRaisesRegex(ValueError, node + " label"):
                contexts.write_bytes(labels + f"/dev/dri/{node} u:object_r:device:s0\n".encode())
                audit(self.disk(), self.tmp)
        contexts.write_bytes(labels)
        mapper = self.put("system/vendor/etc/selinux/vendor_service_contexts", b"# missing mapper")
        rule = (BOARD_DIR / "sepolicy/vendor/service_contexts").read_bytes()
        for bad in (b"# missing mapper", rule + rule, b"mapper/minigbm u:object_r:default_android_service:s0"):
            mapper.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, "mapper/minigbm"):
                audit(self.disk(), self.tmp)
        mapper.write_bytes(rule)
        with self.assertRaisesRegex(ValueError, "missing /metadata"):
            audit(self.disk(), self.tmp)
        (self.root / "metadata").mkdir()
        for dest, src in INSTALL.items():
            if src.startswith(BOARD + "/"):
                data = (BOARD_DIR / src.removeprefix(BOARD + "/")).read_bytes()
            else:
                data = b"private synthetic input"
                path = self.tmp / src
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            self.put(dest, data)
        for name in HAL_BINS:
            self.put("system/vendor/bin/hw/" + name).chmod(0o755)
        for name in DRIVERS:
            self.put("system/vendor/lib/" + name + ".so")
        self.put("system/vendor/apex/com.android.hardware.audio.apex")
        with self.assertRaisesRegex(ValueError, "power-service.example"):
            audit(self.disk(), self.tmp)
        self.power_files()
        with self.assertRaisesRegex(ValueError, "supplicant executable label"):
            audit(self.disk(), self.tmp)
        self.wifi_label = b"u:object_r:hal_wifi_supplicant_default_exec:s0\0"
        manifest = self.put("system/vendor/etc/vintf/manifest/android.hardware.wifi.supplicant.xml", b"""
<manifest type="device"><hal format="aidl"><name>android.hardware.wifi.supplicant</name>
<version>4</version><fqname>ISupplicant/default</fqname></hal></manifest>""")
        with self.assertRaisesRegex(ValueError, "ISupplicant"):
            audit_supplicant(self.disk())
        manifest.write_bytes(manifest.read_bytes().replace(b">4<", b">5<"))
        with self.assertRaisesRegex(ValueError, "supplicant-V5"):
            audit_supplicant(self.disk())
        for library in ("android.hardware.wifi.supplicant-V5-ndk", "android.system.keystore2-V1-ndk",
                        "libkeystore-engine-wifi-hidl", "libnl", "libssl", "libcrypto"):
            self.put("system/vendor/lib/" + library + ".so")
        audit(self.disk(), self.tmp)
        self.put("system/etc/fstab.mid4x10", (BOARD_DIR / "fstab.mid4x10.vm").read_bytes())
        audit(self.disk(), self.tmp)
        self.put("system/etc/fstab.mid4x10", b"wrong")
        with self.assertRaisesRegex(ValueError, "stale copy"):
            audit(self.disk(), self.tmp)

    def test_apex_storage(self):
        prop = b"apexd.config.compressed_apex=false\n"
        settings = self.put("system/build.prop", prop)
        with self.assertRaisesRegex(ValueError, "compressed APEX under"):
            audit_apex_storage(self.disk())
        art = self.root / "system/apex/com.android.art.capex"
        art.rename(art.with_suffix(".apex"))
        audit_apex_storage(self.disk())
        self.put("system/product/apex/another.capex")
        with self.assertRaisesRegex(ValueError, "compressed APEX under /system/product"):
            audit_apex_storage(self.disk())
        for data in (prop.replace(b"false", b"true"), prop + prop, b"other=true"):
            settings.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "property"):
                audit_apex_storage(self.disk())

    def test_incomplete_or_ambiguous_boot(self):
        self.put("system/apex/com.android.art.apex")
        with self.assertRaisesRegex(ValueError, "one APEX"):
            audit(self.disk())
        (self.root / "system/bin/app_process32").chmod(0o644)
        with self.assertRaisesRegex(ValueError, "not executable"):
            audit(self.disk())
        (self.root / "vendor").unlink()
        (self.root / "vendor").symlink_to("/other")
        with self.assertRaisesRegex(ValueError, "root link"):
            audit(self.disk())
