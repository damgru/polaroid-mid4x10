"""Compare stock and Linux ARM RTL8723B NIC downloads without touching a radio."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import extract_wifi
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")
ENTRY = "rtl8723b_FirmwareDownload"


def link_hal(obj):
    # Link only the HAL object. Give external calls unique trap addresses
    # and external data (jiffies, stack guard, kmalloc caches) zeroed RAM.
    base = 0x100000
    undefined = subprocess.check_output(["llvm-nm", "-u", obj], text=True)
    traps = {row.split()[-1]: 0x800000 + 256 * i for i, row in enumerate(undefined.splitlines())}
    with tempfile.TemporaryDirectory() as tmp:
        elf = Path(tmp) / "hal"
        subprocess.run(["ld.lld", f"-Ttext={base:#x}", "-e", ENTRY,
                        *(f"--defsym={name}={addr:#x}" for name, addr in traps.items()),
                        obj, "-o", elf], check=True)
        nm = subprocess.check_output(["llvm-nm", elf], text=True)
        address = next(int(line.split()[0], 16) for line in nm.splitlines() if line.endswith(" " + ENTRY))
        code = subprocess.check_output(["llvm-objcopy", "-O", "binary", elf, "-"])
    return base, code, address, traps


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private matched firmware and Unicorn")
class WifiTransferTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        kernel = matched_kernel(*(Path(os.environ[k]) for k in FILES))
        cls.nic = extract_wifi.extract(kernel)
        cls.raw = decompress(kernel)
        symbols = list(kernel_symbols(cls.raw))
        cls.base = symbols[0][1]
        cls.sym = {k.decode(): v for k, v in symbols}

    def replay(self, stock, *, fault=None):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_PC as PC,
                                       UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR)

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(0x10000, 0x70000)
        adapter, hal, device, fw, payload, done = range(0x10000, 0x70000, 0x10000)

        def put(addr, value):
            cpu.mem_write(addr, struct.pack("<I", value))

        if stock:
            base, code, entry = self.base, self.raw, self.sym[ENTRY]
            names = """_rtw_zmalloc _rtw_mfree _rtw_read8 _rtw_write8 _rtw_read32 _rtw_write32
                       rtw_btcoex_PreLoadFirmware printk rtw_get_current_time rtw_get_passing_time_ms
                       rtw_msleep_os rtw_yield_os""".split()
            traps = {name: self.sym[name] for name in names}
            put(adapter + 0x415c, hal)
            put(adapter + 0x1c, device)
            put(hal + 0x8978 + 0x40, 0x100)  # ODM RTL8723B, normal (non-MP) adapter
            cpu.mem_map(base, 16 << 20)
        else:
            base, code, entry, traps = link_hal(os.environ["WIFI_ARM_OBJECT"])
            cpu.mem_map(base, 0x30000)
            cpu.mem_map(0x800000, 0x10000)
            # Clang 21 offsets in the ARMv7 Linux 7.3.9 SD kernel build.
            put(adapter + 0x3bb0, hal)
            put(adapter + 0x14, device)
            put(device + 0x558, device + 0x1000)
            staged = extract_wifi.load(Path(os.environ["RADIO_PRIVATE"]) / "rtlwifi")
            installed = extract_wifi.load(Path(os.environ["WIFI_PRODUCT"]) / "system/vendor/firmware/rtlwifi")
            self.assertTrue(staged == installed == self.nic)
            put(fw, len(staged))
            put(fw + 4, payload)
            cpu.mem_write(payload, staged)
        cpu.mem_write(base, code)

        missing = fault == "missing"
        retried = False
        ticks = 0
        regs = {0xa0: 1}
        writes = bytearray()
        requests = []
        allocations = iter((0x71000, 0x72000))

        def intercept(vm, pc, size, name):
            nonlocal retried, ticks
            a, b, c = (vm.reg_read(reg) for reg in (R0, R1, R2))
            result = 0
            if name in ("_rtw_zmalloc", "__kmalloc_cache_noprof"):
                result = next(allocations)
            elif name == "request_firmware":
                requests.append(bytes(vm.mem_read(b, 64)).split(b"\0")[0])
                if missing:
                    result = -2
                else:
                    put(a, fw)
            elif name == "kmemdup_noprof":
                self.assertEqual((a, b), (payload, len(self.nic)))
                result = fw + 0x1000
                vm.mem_write(result, bytes(vm.mem_read(a, b)))
            elif name.lstrip("_") == "rtw_read8":
                self.assertEqual(a, adapter)
                result = regs.get(b, 0)
            elif name.lstrip("_") == "rtw_read32":
                self.assertEqual((a, b), (adapter, 0x80))
                self.assertEqual(len(writes), len(self.nic) - 32)
                # Model checksum completion, then the NIC MCU ready bit.
                result = regs[b] | 4
                if result & 2 and fault != "timeout":
                    result |= 0x40
            elif name == "yield":
                self.assertEqual(fault, "timeout")
                ticks += 1
                put(traps["jiffies"], ticks)
            elif name.lstrip("_") in ("rtw_write8", "rtw_write32"):
                result = 1
                self.assertEqual(a, adapter)
                if b >= 0x1000:
                    self.assertTrue(name.endswith("32"))
                    self.assertEqual((regs[0x82] & 7, b - 0x1000), divmod(len(writes), 4096))
                    if fault == "write" and not retried and len(writes) == 8192:
                        self.assertTrue(writes == self.nic[32:32 + 8192])
                        writes.clear()
                        retried = True
                        result = 0
                    else:
                        writes.extend(struct.pack("<I", c))
                else:
                    regs[b] = c
            else:
                self.assertIn(name, {"_rtw_mfree", "rtw_btcoex_PreLoadFirmware", "printk", "_printk",
                                     "rtw_get_current_time", "rtw_get_passing_time_ms", "release_firmware", "kfree"})
            vm.reg_write(R0, result)
            vm.reg_write(PC, vm.reg_read(LR))

        for name, addr in traps.items():
            cpu.hook_add(UC_HOOK_CODE, intercept, name, begin=addr, end=addr)
        cpu.reg_write(R0, adapter)
        cpu.reg_write(R1, 0)
        cpu.reg_write(SP, 0x80000)
        cpu.reg_write(LR, done)
        cpu.emu_start(entry, done, count=500000)
        success = fault not in ("missing", "timeout")
        self.assertEqual((cpu.reg_read(PC), cpu.reg_read(R0)), (done, int(success)))
        self.assertEqual(retried, fault == "write")
        self.assertEqual(ticks > 0, fault == "timeout")
        self.assertEqual(requests, [] if stock else [b"rtlwifi/rtl8723bs_nic.bin"])
        self.assertEqual(len(writes), 0 if missing else len(self.nic) - 32)
        self.assertTrue(missing or writes == self.nic[32:])

    def test_factory_nic(self):
        self.replay(True)

    @unittest.skipUnless(all(os.getenv(k) for k in ("WIFI_ARM_OBJECT", "WIFI_PRODUCT", "RADIO_PRIVATE")),
                         "needs ARM rtl8723b_hal_init.o, product and staged NIC firmware")
    def test_linux_nic(self):
        for fault in (None, "missing", "write", "timeout"):
            with self.subTest(fault=fault):
                self.replay(False, fault=fault)
