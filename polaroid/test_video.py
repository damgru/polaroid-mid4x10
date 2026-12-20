"""Validate the stateless video fixture against an independent H.264 decoder."""
import os
from pathlib import Path
import shutil
import subprocess
import unittest

from check_radio import cells
from ram import h264_frame


class FrameTest(unittest.TestCase):
    def test_idr_fits_avc_bitstream_buffer(self):
        chunks = h264_frame.idr().split(bytes([0, 0, 0, 1]))
        self.assertEqual(chunks.pop(0), b"")
        self.assertEqual(len(chunks), 3)
        for chunk in chunks:
            self.assertEqual(chunk[0], 0x65)
            self.assertLessEqual(len(chunk), 640 * 480 * 3 // 2 - 8)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
    def test_baseline_decode(self):
        frame = h264_frame.headers() + h264_frame.idr()
        result = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-threads", "1",
                                 "-f", "h264", "-i", "pipe:0", "-pix_fmt", "nv12",
                                 "-f", "rawvideo", "pipe:1"], input=frame,
                                stdout=subprocess.PIPE, check=True)
        luma = bytes(16 + (y // 16 * 7 + x // 16 * 3) % 200 for y in range(480) for x in range(640))
        self.assertEqual(len(result.stdout), 640 * 480 * 3 // 2)
        self.assertTrue(result.stdout == luma + bytes([80, 160]) * (640 * 480 // 4))


@unittest.skipUnless(os.getenv("VIDEO_DTB") and os.getenv("STOCK_DTB"), "requires video and stock DTBs")
class VideoHardwareTest(unittest.TestCase):
    def test_hantro_mapping(self):
        stock = Path(os.environ["STOCK_DTB"])
        tree = Path(os.environ["VIDEO_DTB"])
        codec = "/video-codec@10106000"
        mmu = "/iommu@10106800"

        def prop(node, key):
            return subprocess.check_output(["fdtget", tree, node, key], text=True).split()

        for old, new in (("/vpu_service", codec), ("/vpu_mmu", mmu)):
            self.assertEqual(prop(new, "status"), ["disabled"])
            for key in ("reg", "interrupts"):
                self.assertEqual(cells(stock, old, key), cells(tree, new, key))
        self.assertEqual(cells(stock, "/vpu_service", "iommu_enabled"), (1,))
        self.assertEqual(cells(tree, codec, "iommus"), cells(tree, mmu, "phandle"))
        self.assertEqual(cells(tree, codec, "power-domains"), cells(tree, mmu, "power-domains"))
        self.assertIn("rockchip,rk3066-vpu", prop(codec, "compatible"))
        self.assertEqual(prop(codec, "interrupt-names"), ["vepu", "vdpu"])
        self.assertEqual(prop(codec, "clock-names"), ["aclk_vdpu", "hclk_vdpu", "aclk_vepu", "hclk_vepu"])
        # Stock switches between VPU and a separate HEVC block.
        combo = "/vpu_combo@ff9a0000"
        self.assertEqual(cells(stock, combo, "mode_ctrl"), (0x144,))
        self.assertEqual(cells(stock, combo, "mode_bit"), (15,))
        self.assertEqual(cells(stock, "/vpu_service", "dev_mode"), (0,))
        self.assertEqual(cells(stock, "/hevc_service", "dev_mode"), (1,))


@unittest.skipUnless(os.getenv("VDPU_DTB") and os.getenv("STOCK_DTB"), "requires lab and stock DTBs")
class DecoderLabTest(unittest.TestCase):
    def test_video_domain(self):
        tree = Path(os.environ["VDPU_DTB"])
        factory = Path(os.environ["STOCK_DTB"])
        codec = "/video-codec@10106000"
        mmu = "/iommu@10106800"
        pm = "/syscon@100a0000/power-controller"
        cru = "/clock-controller@20000000"

        def prop(node, name):
            return subprocess.check_output(["fdtget", tree, node, name], text=True).split()

        def handle(node):
            value, = cells(tree, node, "phandle")
            return value

        self.assertEqual(prop(codec, "compatible"), ["polaroid,midb147pce51-vdpu"])
        self.assertEqual(cells(tree, codec, "rockchip,grf"), (handle("/syscon@20008000"),))
        self.assertEqual(prop(codec, "interrupt-names"), ["vdpu"])
        self.assertEqual(cells(tree, codec, "interrupts"), cells(factory, "/vpu_service", "interrupts")[3:])
        self.assertEqual(cells(tree, mmu, "interrupts"), cells(factory, "/vpu_mmu", "interrupts"))
        for node, old in ((codec, "/vpu_service"), (mmu, "/vpu_mmu")):
            self.assertEqual(prop(node, "status"), ["okay"])
            self.assertEqual(cells(tree, node, "reg"), cells(factory, old, "reg"))
            self.assertEqual(cells(tree, node, "power-domains"), (handle(pm), 2))
        self.assertEqual(cells(tree, codec, "iommus"), (handle(mmu),))
        self.assertEqual(prop(codec, "clock-names"),
                         ["aclk_vdpu", "hclk_vdpu", "aclk_vepu", "hclk_vepu", "core"])
        clk = handle(cru)
        self.assertEqual(cells(tree, codec, "clocks"), (clk, 197, clk, 462, clk, 196, clk, 461, clk, 134))
        self.assertEqual(cells(tree, codec, "clocks"), cells(tree, pm + "/power-domain@2", "clocks"))
        self.assertEqual(cells(tree, mmu, "clocks"), (clk, 196, clk, 462))
        self.assertEqual(cells(tree, cru, "assigned-clocks"), (clk, 4))
        self.assertEqual(cells(tree, cru, "assigned-clock-rates"), (594000000,))
        self.assertNotIn("assigned-clocks", subprocess.check_output(["fdtget", "-p", tree, codec], text=True).split())
        self.assertEqual(cells(tree, codec + "/clock-plan", "assigned-clocks"), (clk, 197, clk, 196, clk, 134))
        self.assertEqual(cells(tree, codec + "/clock-plan", "assigned-clock-parents"), (clk, 4) * 3)
        self.assertEqual(cells(tree, codec + "/clock-plan", "assigned-clock-rates"), (297000000, 297000000, 198000000))

    def test_lab_dma_not_packaged(self):
        from sd_boot import board_tree
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "unverified display or codec DMA enabled"):
                board_tree(Path(os.environ["VDPU_DTB"]), Path(tmp) / "copy.dtb", None)
