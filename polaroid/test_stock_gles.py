"""Cross-build the stock probe and exercise its pixel checks with software Mesa."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


RAM = Path(__file__).resolve().parent / "ram"
MESA = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")


class StockGlesTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("AVC_AOSP") and os.getenv("AVC_OUT"), "needs the AOSP API 22 sysroot")
    def test_build(self):
        with tempfile.TemporaryDirectory() as work:
            dest = Path(work) / "build"
            subprocess.run([RAM / "build-stock-gles.sh", os.environ["AVC_AOSP"], os.environ["AVC_OUT"], dest],
                           check=True)
            binary = dest / "stock_gles"
            self.assertEqual(binary.read_bytes()[:6], b"\x7fELF\x01\x01")
            info = subprocess.check_output(["readelf", "-d", binary], text=True, env=dict(os.environ, LC_ALL="C"))
            self.assertIn("(HASH)", info)
            self.assertEqual({line.split("[")[1].split("]")[0] for line in info.splitlines() if "(NEEDED)" in line},
                             {"libEGL.so", "libGLESv2.so", "libc.so"})

    @unittest.skipUnless(MESA.is_file() and shutil.which("cc") and shutil.which("pkg-config"),
                         "needs Mesa, cc and pkg-config")
    def test_pixels(self):
        if subprocess.call(["pkg-config", "--exists", "egl", "glesv2"]):
            self.skipTest("needs EGL and GLES2 headers")
        env = dict(os.environ, EGL_PLATFORM="surfaceless", GALLIUM_DRIVER="softpipe",
                   LIBGL_ALWAYS_SOFTWARE="1", __EGL_VENDOR_LIBRARY_FILENAMES=str(MESA))
        # Change only the host entry point, renderer assertion and success label.
        source = (RAM / "stock_gles.c").read_text().replace("void _start(void)", "int main(void)")
        source = source.replace("Mali-400 MP", "softpipe")
        with tempfile.TemporaryDirectory() as work:
            binary = Path(work) / "control"
            for bad in (False, True):
                code = source
                if bad:
                    # Reuse the first frame's uniform on the second draw.
                    code = code.replace("glUniform1f(swap, phase);", "glUniform1f(swap, 0);")
                subprocess.run(["cc", "-x", "c", "-", "-o", binary, "-lEGL", "-lGLESv2"],
                               input=code, text=True, check=True)
                result = subprocess.run([binary], env=env, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, int(bad), result.stdout + result.stderr)
                self.assertIn(b"FAIL p[0]" if bad else b"PASS softpipe GLES2", result.stdout)
