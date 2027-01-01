"""Run the optional RK3126 CIF patch against a private Linux source export."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


KERNEL = Path(__file__).resolve().parent / "kernel"
DRIVER = Path("drivers/media/platform/rockchip/rkcif")


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first)]


class CaptureTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("CAMERA_KERNEL"), "requires Linux 7.3.9 source")
    def test_dvp(self):
        linux = Path(os.environ["CAMERA_KERNEL"])
        src = linux / DRIVER
        patch = KERNEL / "mid4x10-cif-capture.patch"
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            directory = root / DRIVER
            directory.mkdir(parents=True)
            for file in ("rkcif-capture-dvp.c", "rkcif-capture-dvp.h", "rkcif-dev.c"):
                shutil.copyfile(src / file, directory / file)
            apply = ["git", "apply", "--unidiff-zero", "--whitespace=error", patch]
            if subprocess.run([*apply, "--reverse", "--check"], cwd=root, capture_output=True).returncode:
                subprocess.run(apply, cwd=root, check=True)
            dev = (directory / "rkcif-dev.c").read_text()
            self.assertRegex(dev, r'"rockchip,rk3126-cif",\s+\.data = &rk3126_cif_match_data,')
            self.assertRegex(dev, r'"rockchip,px30-vip",\s+\.data = &px30_vip_match_data,')
            self.assertRegex(dev, r'px30_vip_clks\[\] = \{\s+"aclk",\s+"hclk",\s+"pclk",\s+\};')
            dvp = (directory / "rkcif-capture-dvp.c").read_text()
            stream = (src / "rkcif-stream.c").read_text()
            interface = (src / "rkcif-interface.c").read_text()
            bus = (linux / "include/media/v4l2-mediabus.h").read_text()
            flags = [line for line in bus.splitlines() if line.startswith(
                ("#define V4L2_MBUS_PCLK_", "#define V4L2_MBUS_HSYNC_", "#define V4L2_MBUS_VSYNC_"))]
            (root / "bus.inc").write_text("\n".join(flags) + "\n")
            px30 = section(dvp, "const struct rkcif_dvp_match_data rkcif_px30_vip_dvp_match_data",
                           "\n};")
            parts = [
                section(dvp, "static const struct rkcif_input_fmt rk3126_dvp_in_fmts",
                        "static const struct rkcif_input_fmt rk3568_dvp_in_fmts"),
                "static const struct rkcif_dvp_match_data rkcif_px30_vip_dvp_match_data = {"
                + px30[px30.index(".has_scaler ="):] + "\n};",
                section(dev, "static const char *const px30_vip_clks", "static const char *const rk3568_vicap_clks"),
                section(dev, "static int rkcif_runtime_resume(", "static const struct dev_pm_ops"),
                interface[interface.index("const struct rkcif_input_fmt *\nrkcif_interface_find_input_fmt("):],
                stream[stream.index("const struct rkcif_output_fmt *\nrkcif_stream_find_output_fmt("):],
                section(stream, "void rkcif_stream_pingpong(", "static int rkcif_stream_init_buffers("),
                section(dvp, "static inline unsigned int rkcif_dvp_get_addr(", "int rkcif_dvp_register("),
            ]
            if os.getenv("LEGACY_CIF"):
                old = Path(os.environ["LEGACY_CIF"]).read_text(encoding="latin-1")
                regs = re.findall(r"\[RKCIF_DVP_(\w+)\] = (0x[0-9a-f]+)", parts[0])
                self.assertEqual(len(regs), 16)
                for key, offset in regs:
                    reference = re.search(r"#define\s+CIF_CIF_" + key + r"\s+(0x[0-9a-f]+)", old)
                    self.assertIsNotNone(reference, key)
                    self.assertEqual(int(reference[1], 16), int(offset, 16), key)
            (root / "capture.inc").write_text("\n".join(parts))
            subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Werror", "-I", root, "-I", src,
                            KERNEL / "test_cif_capture.c", "-o", root / "capture"], check=True)
            subprocess.run([root / "capture"], cwd=root, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
