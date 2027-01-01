"""Check which minigbm allocations keep llvmpipe tile alignment."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from android.build_minigbm_probe import probe_sources


SOURCE = r"""
#include <stdint.h>
#include <assert.h>
enum { BO_USE_CAMERA_WRITE = 1, BO_USE_SW_READ_OFTEN = 2,
       BO_USE_SW_WRITE_OFTEN = 4, DRM_FORMAT_R8 = 8, MESA_LLVMPIPE_TILE_SIZE = 64 };
#define ALIGN(n, a) (((n) + (a) - 1) & ~((a) - 1))
static int lines(int format, int height, uint64_t use_flags)
{
    int aligned_height = height;
    aligned_height = ALIGN(aligned_height, MESA_LLVMPIPE_TILE_SIZE);
    return aligned_height;
}
int main(void)
{
    assert(lines(8, 1, 7) == 1);
    assert(lines(8, 1, 15) == 64);
    assert(lines(8, 1, 3) == 64);
    assert(lines(8, 2, 7) == 64);
    assert(lines(8, 65, 7) == 128);
    assert(lines(9, 1, 7) == 64);
}
"""


class BlobAlignment(unittest.TestCase):
    def test_only_single_row_cpu_camera(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            tmp = root / "probe"
            tmp.mkdir()
            (root / "Android.bp").write_text(
                'name: "minigbm_core_files", srcs: ["drv.c", "drv_helpers.c", '
                '"rockchip.c", "dumb_driver.c"]')
            original = root / "drv_helpers.c"
            original.write_text(SOURCE)
            files = probe_sources(root, tmp)
            self.assertEqual(original.read_text(), SOURCE)
            self.assertEqual(files[1], tmp / original.name)
            subprocess.run(["cc", "-Wall", "-Werror", files[1], "-o", "check"],
                           cwd=tmp, check=True)
            subprocess.run(["./check"], cwd=tmp, check=True)
            for content in ("", SOURCE * 2):
                original.write_text(content)
                with self.assertRaisesRegex(ValueError, "alignment"):
                    probe_sources(root, tmp)
