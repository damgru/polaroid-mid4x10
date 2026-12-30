"""Replay the RTL8723BS address setter through Linux Ethernet and HAL initialization."""
import errno
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE") and os.getenv("WIFI_ARM_ETH"),
                     "requires private ARM r8723bs.ko, matching eth.o and Unicorn")
class WifiAddressTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, _ = link_driver(os.environ["WIFI_ARM_ETH"])

    def replay(self, candidate, error=0, *, up=False, running=False, suspended=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_R3 as R3, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x70000)
        addr, bus, adapter, net, done = range(0x10000, 0x60000, 0x10000)
        original = bytes.fromhex("020000000001")

        def put(address, value):
            cpu.mem_write(address, struct.pack("<I", value))

        put(bus, adapter)
        put(adapter + 0x14, bus)
        put(net + 0x680, adapter)
        put(net + 0x88, running)
        put(adapter + 0x3c28, up)
        cpu.mem_write(bus + 0x4a2, bytes([suspended]))
        cpu.mem_write(adapter + 0x3950, original)
        cpu.mem_write(addr, b"\x01\x00" + candidate)
        commits, writes = [], []

        def observe(cpu, address, size, data):
            a, b, c = (cpu.reg_read(reg) for reg in (R0, R1, R2))
            if address == self.sym["dev_addr_mod"]:
                self.assertEqual((a, b, cpu.reg_read(R3)), (net, 0, 6))
                commits.append(bytes(cpu.mem_read(c, 6)))
            else:
                self.assertEqual(a, adapter)
                writes.append((b, c))
            cpu.reg_write(R0, 0)
            cpu.reg_write(PC, cpu.reg_read(LR))

        for name in ("dev_addr_mod", "rtw_write8"):
            target = self.sym[name]
            cpu.hook_add(UC_HOOK_CODE, observe, begin=target, end=target)

        def run(name, arg):
            cpu.reg_write(SP, 0x7ff00)
            cpu.reg_write(R0, arg)
            cpu.reg_write(R1, addr)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=1000)
            self.assertEqual(cpu.reg_read(PC), done)
            return cpu.reg_read(R0)

        self.assertEqual(run("rtw_net_set_mac_address", net), (-error) & 0xffffffff)
        self.assertEqual(commits, [] if error else [candidate])
        self.assertEqual(writes, [])
        # Model the next HAL initialization separately, never a live radio change.
        run("hal_init_macaddr", adapter)
        self.assertEqual(writes, list(enumerate(original if error else candidate, 0x610)))

    def test_address_before_open(self):
        self.replay(bytes.fromhex("020000000002"))

    def test_rejections_preserve_address(self):
        for invalid in (bytes(6), bytes.fromhex("010000000001"), b"\xff" * 6):
            with self.subTest(invalid=invalid):
                self.replay(invalid, errno.EADDRNOTAVAIL)
        for state in ("up", "running", "suspended"):
            with self.subTest(state=state):
                self.replay(bytes.fromhex("020000000002"), errno.EBUSY, **{state: True})
