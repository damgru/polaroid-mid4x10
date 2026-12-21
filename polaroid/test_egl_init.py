"""Run the patched Android display methods with an injected driver failure."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.getenv("EGL_AOSP"), "set EGL_AOSP to the pristine Android 17 checkout")
class EglInitTest(unittest.TestCase):
    def test_driver_failure_and_retry(self):
        helpers = Path(__file__).resolve().parent / "android"
        relative = Path("opengl/libs/EGL/egl_display.cpp")
        source = Path(os.environ["EGL_AOSP"]) / "frameworks/native" / relative
        with tempfile.TemporaryDirectory() as output:
            work = Path(output)
            copy = work / relative
            copy.parent.mkdir(parents=True)
            copy.write_bytes(source.read_bytes())
            subprocess.run(["git", "apply", helpers / "mid4x10-egl-init.patch"], cwd=work, check=True)
            text = copy.read_text()
            start = text.index("EGLBoolean egl_display_t::initialize(")
            end = text.index("void egl_display_t::loseCurrent(", start)
            (work / "methods.inc").write_text(text[start:end])
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-pthread", "-I", work,
                            helpers / "test_egl_init.cpp", "-o", work / "retry"], check=True)
            subprocess.run([work / "retry"], cwd=work, timeout=10, check=True)
