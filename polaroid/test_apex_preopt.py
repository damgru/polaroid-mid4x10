"""Portable unit checks and optional ARM product checks, no live devices."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from android import build_apex_preopt as pre


class Profile(unittest.TestCase):
    def test_exact_profile(self):
        jobs = pre.targets()
        self.assertEqual(len(jobs), 21)
        self.assertEqual(len({name.split("/")[2] for name in jobs}), 15)
        self.assertEqual(len(set(map(pre.stem, jobs))), 21)
        self.assertEqual(sum(not libs for libs in jobs.values()), 13)
        self.assertFalse(any("SafetyCenterResources" in name for name in jobs))
        self.assertIn("apex@com.android.wifi@app@WifiDialog@CP2A.260605.016@WifiDialog.apk@classes",
                      set(map(pre.stem, jobs)))
        with self.assertRaises(ValueError):
            pre.stem("/apex/../not-this-build.apk")

    def test_media_filter_scope(self):
        for path in pre.targets():
            self.assertEqual(pre.compiler_filter(path, False), "verify")
            expected = "speed" if Path(path).name == "MediaProvider.apk" else "verify"
            self.assertEqual(pre.compiler_filter(path, True), expected)
        self.assertEqual(pre.compiler_filter("/system/Launcher3QuickStep.apk", False), "verify")
        with self.assertRaisesRegex(ValueError, "APEX location"):
            pre.compiler_filter("/tmp/MediaProvider.apk", True)

    def test_order_and_no_code(self):
        libs = {Path(p).name: v for p, v in pre.targets().items()}
        self.assertEqual(pre.context(libs["WifiDialog.apk"]), "PCL[]")
        self.assertEqual(libs["DeviceLockController.apk"][0], pre.HTTP)
        self.assertEqual(libs["PermissionController.apk"][-1], pre.HTTP)
        self.assertEqual(libs["HealthConnectController.apk"], libs["PermissionController.apk"])
        self.assertEqual(libs["Photopicker.apk"], pre.WINDOW)
        self.assertEqual(pre.jar_path(pre.HTTP), "framework/org.apache.http.legacy.jar")
        self.assertEqual(pre.jar_path(pre.WINDOW[0]), "system_ext/framework/androidx.window.extensions.jar")

    def test_checksum(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("classes.dex", b"fixture")
            expected = archive.getinfo("classes.dex").CRC ^ 1
        self.assertEqual(pre.checksum(data.getvalue()), expected)
        with zipfile.ZipFile(data, "a") as archive:
            archive.writestr("classes2.dex", b"extra")
        with self.assertRaises(ValueError):
            pre.checksum(data.getvalue())

    def test_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as name:
            parent = Path(name)
            image = parent / "system.img"
            image.touch()
            with self.assertRaisesRegex(ValueError, "raw"):
                pre.generate(parent / "out", image, parent / "new")
            with patch.object(Path, "stat", return_value=os.stat_result((0o100600, 0, 0, 0, 0, 0,
                                                                        2**31, 0, 0, 0))):
                with self.assertRaisesRegex(ValueError, "fresh"):
                    pre.generate(parent / "out", image, image)
            self.assertEqual(image.stat().st_size, 0)
        with self.assertRaises(ValueError):
            pre.read_ext4("unused", "/../file")

    def test_mismatched_apk(self):
        name = next(iter(pre.targets()))
        with patch.object(pre, "read_ext4", return_value=b"x"), \
                patch.object(Path, "read_bytes", return_value=b"x"), \
                patch.object(pre, "apks", side_effect=[{name: b"a"}, {name: b"b"}]):
            with self.assertRaisesRegex(ValueError, "APK differs"):
                list(pre.inputs(Path("."), "unused", [name]))

    def test_distinct_tags(self):
        data = b"\0bootclasspath\0primary\0classpath\0PCL[]\0"
        self.assertEqual(pre.tag(data, "classpath"), "PCL[]")
        with self.assertRaises(ValueError):
            pre.tag(data, "apex-versions")


OUT = os.getenv("MID4X10_PREOPT_OUT")
RESULT = os.getenv("MID4X10_PREOPT_RESULT")
IMAGE = os.getenv("MID4X10_PREOPT_STAGED_IMAGE")


@unittest.skipUnless(OUT and RESULT, "requires matching private OUT and generated artifacts")
class ArmProduct(unittest.TestCase):
    def setUp(self):
        self.system = Path(OUT) / "target/product/mid4x10/system"
        self.result = Path(RESULT)
        self.arm = self.result / "arm"
        self.jobs = json.loads((self.result / "manifest.json").read_text())["jobs"]
        self.ref = (self.system / pre.REF).read_bytes()

    def test_all_pairs(self):
        self.assertEqual(set(self.jobs), set(pre.targets()))
        self.assertEqual(len(list(self.arm.iterdir())), 42)
        for path, libs in pre.targets().items():
            with self.subTest(path=path):
                stored = pre.context([f"{s}*{pre.checksum((self.system / pre.jar_path(s)).read_bytes())}"
                                      for s in libs])
                self.assertEqual(self.jobs[path]["stored_clc"], stored)
                pair = []
                for ext in ("odex", "vdex"):
                    data = (self.arm / (pre.stem(path) + "." + ext)).read_bytes()
                    self.assertEqual(self.jobs[path][ext + "_sha256"], pre.sha(data))
                    pair.append(data)
                speed = os.getenv("MID4X10_PREOPT_MEDIA_SPEED") == "1"
                pre.verify(self.ref, *pair, path, stored, media_speed=speed)
                if Path(path).name == "MediaProvider.apk":
                    with self.assertRaisesRegex(ValueError, "invalid compilation"):
                        pre.verify(self.ref, *pair, path, stored, media_speed=not speed)

    def test_reject_stale_tags(self):
        path = next(iter(self.jobs))
        name = pre.stem(path)
        odex = (self.arm / (name + ".odex")).read_bytes()
        vdex = (self.arm / (name + ".vdex")).read_bytes()
        clc = self.jobs[path]["stored_clc"]
        for bad, companion, target, context in (
                (odex, vdex, path + "x", clc), (odex, vdex, path, clc + "x"),
                (odex.replace(b"\0verify\0", b"\0speed\0"), vdex, path, clc),
                (odex, b"wrong", path, clc), (b"invalid", vdex, path, clc)):
            with self.assertRaises(ValueError):
                pre.verify(self.ref, bad, companion, target, context)

    @unittest.skipUnless(IMAGE, "requires staged raw VM image")
    def test_staged_bytes(self):
        for file in self.arm.iterdir():
            self.assertEqual(file.read_bytes(),
                             pre.read_ext4(IMAGE, "/system/framework/oat/arm/" + file.name), file.name)


if __name__ == "__main__":
    unittest.main()
