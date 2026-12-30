"""Compile the Android 17 directory setup and JNI quota path against fake attributes."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.getenv("DW_WIDGET_AOSP"), "needs the Android 17 checkout")
class StorageProjectsTest(unittest.TestCase):
    def test_project_ownership(self):
        aosp = Path(os.environ["DW_WIDGET_AOSP"]).resolve()
        helpers = Path(__file__).resolve().parent / "android"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)

            def patched(tree, path, patch):
                target = work / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((aosp / tree / path).read_bytes())
                subprocess.run(["git", "apply", helpers / patch], cwd=work, check=True)
                return target.read_text()

            vold = patched("system/vold", "model/EmulatedVolume.cpp", "mid4x10-vold-media-projects.patch")
            jni = patched("frameworks/base", "core/jni/android_os_storage_StorageManager.cpp",
                          "mid4x10-storage-project-id.patch")
            start = vold.index("static void prepareMid4x10MediaProjects()")
            end = vold.index("static const char* kSdcardFsPath", start)
            mount = vold.index("        if (!mUseSdcardFs && user_id == 0")
            fuse = vold.index("        res = MountUserFuse(", mount)
            self.assertLess(vold.index("PrepareAndroidDirs(volumeRoot)"), mount)
            (work / "prepare.inc").write_text(vold[start:end])
            (work / "mount.inc").write_text(vold[mount:fuse])
            begin = jni.index("jboolean android_os_storage_StorageManager_setQuotaProjectId(")
            (work / "quota.inc").write_text(jni[begin:jni.index("\n}", begin) + 2])
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", "-I", work, "-isystem", aosp / "system/libbase/include",
                            helpers / "test_storage_projects.cpp", "-o", work / "projects"], check=True)
            subprocess.run([work / "projects"], cwd=work, timeout=10, check=True)
            # For a diagnostic build, apply the VM instrumentation first.
            patched("frameworks/base", "core/jni/android_os_storage_StorageManager.cpp",
                    "mid4x10-vm-media-projects.patch")
            subprocess.run(["git", "apply", helpers / "mid4x10-storage-project-id.patch"],
                           cwd=work, check=True)


class ProjectEvidenceTest(unittest.TestCase):
    def test_requires_consistent_provider_evidence(self):
        from check_storage_projects import verify
        log = (b"I/am_proc_start( 10): [0,42,10001,com.android.providers.media.module,service]\n"
               b"I/am_proc_bound( 10): [0,42,com.android.providers.media.module]\n")
        for i in range(4):
            log += (b"W/StorageManager( 42): MID4X10-quota-dir %d uid=10001 owner=%d "
                    b"project=%d requested=1000 inherit=0\r\n"
                    % (i, 10001 if i == 3 else 1023, 0 if i == 3 else 1000))
        verify(log, True)
        for invalid in (log.replace(b"[0,42,", b"[0,43,", 1),
                        log.replace(b" 42)", b" 43)", 1),
                        log.replace(b"uid=10001", b"uid=10002", 1),
                        log.replace(b"owner=1023", b"owner=10001", 1),
                        log.replace(b"inherit=0", b"inherit=1", 1),
                        log.replace(b"project=1000", b"project=0", 1),
                        log + b"E/StorageManager( 42): unexpected failure\n",
                        log + log):
            with self.assertRaises(ValueError):
                verify(invalid, True)
        with self.assertRaises(ValueError):
            verify(log, False)
