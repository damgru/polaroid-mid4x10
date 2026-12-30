"""Check ARMv7 station management frame ownership and cfg80211 notifications."""
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiAssociationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += ["rtw_alloc_xmitframe_ext", "rtw_alloc_xmitbuf_ext", "update_mgntframe_attrib",
                  "get_rate_set", "dump_mgntframe", "rtw_cfg80211_inform_bss",
                  "rtw_cfg80211_check_bss", "rtw_to_roam"]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, mode, roam=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0xa0000)
        adapter, net, wdev, tx, buf, data, saved, rsp, scanned, done = range(0x10000, 0xb0000, 0x10000)

        def put(addr, value):
            cpu.mem_write(addr, struct.pack("<I", value))

        def get(addr):
            return struct.unpack("<I", cpu.mem_read(addr, 4))[0]

        # Clang ARMv7 board layout. Seed one station and its scan result.
        mlme = adapter + 24
        network = adapter + 1392 + 1232 + 268
        current = mlme + 120 + 28
        put(adapter + 15528, wdev)
        put(adapter + 0x3bfc, net)
        put(wdev + 4, 2)
        put(mlme + 4, 9)
        put(mlme + 1036, scanned)
        put(buf + 16, data)
        for bss in (network, current, scanned + 28):
            cpu.mem_write(bss + 4, bytes.fromhex("02 00 00 00 00 01"))
            cpu.mem_write(bss + 12, struct.pack("<I32s", 3, b"lab"))
            put(bss + 76, 2)
        req_ie = bytes.fromhex("00 03 6c 61 62 01 01 02")
        resp_ie = bytes.fromhex("01 01 02")
        events = []

        def hook(cpu, address, size, data_arg):
            name = self.stubs.get(address)
            if not name:
                return
            a, b, c = (cpu.reg_read(reg) for reg in (R0, R1, R2))
            result = 0
            if name == "memset":
                cpu.mem_write(a, bytes([b]) * c)
                result = a
            elif name == "memcpy":
                cpu.mem_write(a, bytes(cpu.mem_read(b, c)))
                result = a
            elif name == "bcmp":
                result = int(cpu.mem_read(a, c) != cpu.mem_read(b, c))
            elif name == "rtw_alloc_xmitframe_ext":
                result = tx
            elif name == "rtw_alloc_xmitbuf_ext":
                result = buf
            elif name == "get_rate_set":
                cpu.mem_write(b, b"\x02")
                put(c, 1)
            elif name == "kmemdup_noprof":
                if mode != "oom":
                    cpu.mem_write(saved, bytes(cpu.mem_read(a, b)))
                    result = saved
            elif name == "dump_mgntframe":
                # TX may reuse the buffer immediately after submission.
                self.assertEqual(b, tx)
                if mode == "reuse":
                    cpu.mem_write(data, bytes(512))
                events.append("tx")
            elif name == "rtw_cfg80211_check_bss":
                result = 1
            elif name == "rtw_to_roam":
                result = int(roam)
            elif name in ("cfg80211_connect_done", "cfg80211_roamed"):
                self.assertEqual(a, net)
                is_roam = name == "cfg80211_roamed"
                status = 0 if is_roam else get(b)
                fields = b if is_roam else b + 4
                events.append((name, status, struct.unpack("<4I", cpu.mem_read(fields, 16))))
            elif name == "cfg80211_disconnected":
                self.assertEqual(a, net)
                events.append(name)
            elif name not in ("update_mgntframe_attrib", "rtw_cfg80211_inform_bss",
                               "ieee80211_get_channel_khz"):
                self.fail(name)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        def call(name):
            cpu.reg_write(SP, 0xaff00)
            cpu.reg_write(R0, adapter)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=20000)
            self.assertEqual(cpu.reg_read(PC), done)

        cpu.hook_add(UC_HOOK_CODE, hook)
        if mode == "disconnect":
            call("rtw_cfg80211_indicate_disconnect")
            put(mlme + 4, 8)
            call("rtw_cfg80211_indicate_disconnect")
            self.assertEqual(events, ["cfg80211_disconnected",
                                      ("cfg80211_connect_done", 1, (0, 0, 0, 0))])
            return

        req, resp = saved + 28, rsp + 30
        cpu.mem_write(rsp, b"\x10" + bytes(29) + resp_ie)
        put(mlme + 1280, rsp)
        put(mlme + 1284, 30 + len(resp_ie))
        if mode in ("tx", "reuse", "oom", "no_response"):
            if mode == "no_response":
                resp = 0
                put(mlme + 1280, 0)
                put(mlme + 1284, 0)
            call("issue_assocreq")
            self.assertEqual(events, ["tx"])
            events.clear()
            if mode == "oom":
                req = 0
            else:
                self.assertEqual(cpu.mem_read(saved + 28, len(req_ie)), req_ie)
        elif mode == "reassoc":
            cpu.mem_write(saved, b"\x20" + bytes(33) + req_ie)
            cpu.mem_write(rsp, b"\x30")
            req = saved + 34
            put(mlme + 1272, saved)
            put(mlme + 1276, 34 + len(req_ie))
        else:
            req = resp = 0
            req_len, resp_len = {"missing": (0, 0), "short": (27, 29),
                                 "empty": (28, 30), "wrong": (36, 33)}[mode]
            if mode == "wrong":
                cpu.mem_write(saved, b"\x10")
                cpu.mem_write(rsp, b"\x00")
            put(mlme + 1272, saved if req_len else 0)
            put(mlme + 1276, req_len)
            put(mlme + 1280, rsp if resp_len else 0)
            put(mlme + 1284, resp_len)
        call("rtw_cfg80211_indicate_connect")
        expected = (req, len(req_ie) if req else 0, resp, len(resp_ie) if resp else 0)
        self.assertEqual(events, [("cfg80211_roamed" if roam else "cfg80211_connect_done", 0, expected)])

    def test_completion(self):
        for roam in (False, True):
            for mode in ("tx", "reuse", "oom", "no_response", "reassoc",
                         "missing", "short", "empty", "wrong"):
                with self.subTest(mode=mode, roam=roam):
                    self.replay(mode, roam)

    def test_disconnect_and_failed_join(self):
        self.replay("disconnect")
