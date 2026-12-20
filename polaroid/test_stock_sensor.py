"""Replay the private stock STK8312 layout and post-filter arithmetic without I/O."""
import os
from pathlib import Path
import struct
import unittest

from check_radio import cells
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")
NODE = "/i2c@2005a000/sensor@3d"


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private matched images and Unicorn")
class StockSensorTest(unittest.TestCase):
    def test_layout_and_sample_transform(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP

        dtb, boot, recovery = (Path(os.environ[k]) for k in FILES)
        layout, = cells(dtb, NODE, "layout")
        self.assertEqual(layout, 6)
        for axis in "xyz":
            self.assertEqual(cells(dtb, NODE, "revert_" + axis), (0,))
        raw = decompress(matched_kernel(dtb, boot, recovery))
        symbols = list(kernel_symbols(raw))
        base = symbols[0][1]
        probe, = (v for (n, v), (after, _) in zip(symbols, symbols[1:])
                  if (n, after) == (b"sensor_probe", b"gsensor_set_orientation_online"))
        # Several accelerometer drivers have a local sensor_report_value.
        report, = (v for (prev, _), (name, v), (after, _) in zip(symbols, symbols[1:], symbols[2:])
                   if (prev, name, after) == (b"STK831x_Tune", b"sensor_report_value", b"STK831x_Init"))

        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        board, sensor, stack = 0x10000, 0x11000, 0x12000
        vm.mem_map(board, 0x3000)

        def run(start, end):
            vm.reg_write(UC_ARM_REG_R4, board)
            vm.reg_write(UC_ARM_REG_R5, sensor)
            vm.reg_write(UC_ARM_REG_SP, stack)
            vm.emu_start(start, end, count=80)
            self.assertEqual(vm.reg_read(UC_ARM_REG_PC), end)

        # Image-specific offsets from sensor_probe's layout switch to its join.
        vm.mem_write(board + 48, struct.pack("<I", layout))
        vm.mem_write(board + 72, b"\x55" * 9)
        run(probe + 0x1ec, probe + 0x334)
        self.assertEqual(struct.unpack("9b", vm.mem_read(board + 72, 9)),
                         (0, -1, 0, -1, 0, 0, 0, 0, -1))

        hal = Path(__file__).parent / "android/mid4x10/sensors/Sensors.cpp"
        self.assertIn("Payload::Vec3 vector = {-s.y * kScale, -s.x * kScale, -s.z * kScale,",
                      " ".join(hal.read_text().split()))

        # Enter after filtering and stop before gsensor_report_value or its
        # unchanged-sample branch. Stock counts are not Android SI units.
        for axis in range(3):
            for value in range(-128, 128):
                sample = [0, 0, 0]
                sample[axis] = value
                x, y, z = sample
                vm.mem_write(stack + 28, struct.pack("<iii", *sample))
                vm.mem_write(stack + 16, b"\x55" * 12)
                run(report + 0x288, report + 0x338)
                result = struct.unpack("<iii", vm.mem_read(stack + 16, 12))
                self.assertEqual(result, tuple(v * 46875 for v in (-y, -x, -z)), sample)
