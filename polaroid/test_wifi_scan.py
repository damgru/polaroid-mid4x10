"""Exercise cfg80211 request ownership and channel selection on ARMv7."""
import errno
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiScanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += ["rtw_ps_deny", "rtw_ps_deny_cancel", "_rtw_pwr_wakeup", "rtw_is_scan_deny",
                  "rtw_sitesurvey_cmd", "rtw_cfg80211_surveydone_event_callback"]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, channels, error=0, fault=None, state=0, aborted=False, target=b""):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_R3 as R3, UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR
        from unicorn.arm_const import UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        adapter, net, phy, wdev, req, ssid, done = range(0x10000, 0x80000, 0x10000)

        def put(addr, value):
            cpu.mem_write(addr, struct.pack("<I", value))

        def get(addr):
            return struct.unpack("<I", cpu.mem_read(addr, 4))[0]

        # Linux 7.3.9 SD profile. A full channel plan has no trailing zero.
        slot = adapter + 0x3cb4
        put(adapter + 0x3cac, wdev)
        put(adapter + 0x1c, state)
        for i in range(14):
            put(adapter + 1432 + i * 8, i + 1)
        if fault == "busy":
            put(adapter + 0x18 + 1180 + 12, 1)
            put(self.sym["jiffies"], 60000)
        if target:
            put(req, req + 2048)
            put(req + 4, 1)
            cpu.mem_write(req + 2048, struct.pack("<32sB", target, len(target)))
        put(net + 0x680, adapter)
        put(wdev, phy)
        put(wdev + 16, net)
        put(req + 52, wdev)
        put(req + 76, phy)
        put(req + 8, len(channels))
        for i, (number, flags) in enumerate(channels):
            ch = req + 4096 + 64 * i
            put(req + 100 + 4 * i, ch)
            cpu.mem_write(ch + 10, struct.pack("<HI", number, flags))

        held, commands, completed, power = [], [], [], []

        def hook(cpu, address, size, data):
            name = self.stubs.get(address)
            if not name:
                return
            a, b, c, d = (cpu.reg_read(reg) for reg in (R0, R1, R2, R3))
            result = 0
            if name == "_raw_spin_lock_bh":
                self.assertNotIn(a, held)
                held.append(a)
            elif name == "_raw_spin_unlock_bh":
                self.assertEqual(held.pop(), a)
            elif name == "memset":
                cpu.mem_write(a, bytes([b]) * c)
                result = a
            elif name == "memcpy":
                cpu.mem_write(a, bytes(cpu.mem_read(b, c)))
                result = a
            elif name in ("rtw_ps_deny", "rtw_ps_deny_cancel"):
                power.append(name)
            elif name == "_rtw_pwr_wakeup":
                result = int(fault != "wake")
            elif name == "rtw_is_scan_deny":
                result = int(fault == "deny")
            elif name == "__kmalloc_cache_noprof":
                result = 0 if fault == "memory" else ssid
            elif name == "rtw_sitesurvey_cmd":
                self.assertEqual(held, [adapter + 0x18])
                self.assertEqual(get(b), len(target))
                if target:
                    self.assertEqual(cpu.mem_read(b + 4, len(target)), target)
                count = get(cpu.reg_read(SP))
                self.assertLessEqual(count, 51)
                commands.append([struct.unpack("<H2xI", cpu.mem_read(d + 8 * i, 8))
                                 for i in range(count)])
                result = int(fault != "queue")
            elif name == "cfg80211_scan_done":
                completed.append((a, cpu.mem_read(b + 14, 1)[0]))
            elif name not in ("kfree", "rtw_cfg80211_surveydone_event_callback"):
                self.fail(name)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        def call(name, a, b):
            cpu.reg_write(SP, 0x9ff00)
            cpu.reg_write(R0, a)
            cpu.reg_write(R1, b)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=20000)
            self.assertEqual(cpu.reg_read(PC), done)
            self.assertFalse(held)
            return cpu.reg_read(R0)

        cpu.hook_add(UC_HOOK_CODE, hook)
        self.assertEqual(call("cfg80211_rtw_scan", phy, req), (-error) & 0xffffffff)
        self.assertEqual(get(slot), 0 if error else req)
        self.assertFalse(completed)
        if error:
            self.assertEqual(len(commands), int(fault == "queue"))
        else:
            repeats = 6 if len(channels) == 1 else 3 if len(channels) <= 4 else 1
            self.assertEqual(commands, [[item for item in channels
                                         if not item[1] & 1 and 1 <= item[0] <= 14
                                         for _ in range(repeats)]])
            other = req + 1024
            cpu.mem_write(other, bytes(cpu.mem_read(req, 512)))
            self.assertEqual(call("cfg80211_rtw_scan", phy, other), (-errno.EBUSY) & 0xffffffff)
            self.assertEqual(get(slot), req)
            self.assertEqual(len(commands), 1)
        for _ in range(2):
            call("rtw_cfg80211_indicate_scan_done", adapter, int(aborted))
        self.assertEqual(get(slot), 0)
        self.assertEqual(completed, [] if error else [(req, int(aborted))])
        attempts = 0 if fault == "wps" or not channels or len(channels) > 51 else 1 if error else 2
        self.assertEqual(power, ["rtw_ps_deny", "rtw_ps_deny_cancel"] * attempts)

    def test_refused(self):
        for fault, error, state in (("wake", errno.EIO, 0), ("memory", errno.ENOMEM, 0),
                                    ("deny", errno.EBUSY, 0), ("queue", errno.EIO, 0),
                                    ("survey", errno.EBUSY, 0x800), ("link", errno.EBUSY, 0x80),
                                    ("busy", errno.EBUSY, 0), ("wps", errno.EBUSY, 0x110)):
            with self.subTest(fault=fault):
                self.replay([(6, 0)], error, fault, state)

    def test_directed(self):
        self.replay([(6, 0)], target=b"mid4x10-test")

    def test_channels(self):
        for channels in ([], [(1, 1)], [(36, 0)], [(6, 0)] * 52):
            with self.subTest(invalid=len(channels), first=channels[:1]):
                self.replay(channels, errno.EINVAL)
        for count in (1, 2, 4, 5, 14):
            with self.subTest(count=count):
                self.replay([(i, 2 if i == 1 else 0) for i in range(1, count + 1)])
        self.replay([(1, 1), (6, 0), (13, 2), (36, 0)], aborted=True)
