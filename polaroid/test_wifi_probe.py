"""Run the ARMv7 SDIO probe through cfg80211, netdev and IRQ registration."""
import errno
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiProbeTest(unittest.TestCase):
    stages = ("wiphy_new_nm", "band", "wiphy_register", "wdev", "rtw_init_netdev_name",
              "register_netdev", "sdio_alloc_irq")

    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += [
            "devobj_init", "sdio_init", "rtw_reset_continual_io_error", "rtw_init_netdev",
            "rtw_hal_data_init", "rtw_init_io_priv", "rtl8723b_read_chip_version",
            "rtl8723bs_interface_configure", "hal_btcoex_Initialize", "rtw_read_adapter_info",
            "rtw_init_drv_sw", "rtw_regd_init", "rtw_macaddr_cfg", "rtw_sdio_disable_interrupt",
            "rtw_init_netdev_name", "sdio_alloc_irq", "rtw_cfg80211_indicate_scan_done",
            "free_mlme_ap_info", "rtw_cancel_all_timer", "rtw_dev_unload", "rtw_free_drv_sw",
            "sdio_deinit", "devobj_deinit",
        ]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, fault):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_SP as SP
        from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        func, bus, adapter, net, phy, band, wdev, done = range(0x10000, 0x90000, 0x10000)
        # rtw_init_netdev links both objects on this ARMv7 SD kernel.
        cpu.mem_write(adapter + 0x3bfc, struct.pack("<I", net))
        cpu.mem_write(net + 0x680, struct.pack("<I", adapter))
        alloc = iter(["band", "wdev"])
        values = {"devobj_init": bus, "vzalloc_noprof": adapter, "rtw_init_netdev": net,
                  "rtw_init_io_priv": 1, "rtw_init_drv_sw": 1, "wiphy_new_nm": phy,
                  "band": band, "wdev": wdev, "sdio_alloc_irq": 1}
        calls = []

        def hook(cpu, address, size, data):
            name = self.stubs.get(address)
            if not name:
                return
            if name == "__kmalloc_cache_noprof":
                name = next(alloc)
            calls.append((name, cpu.reg_read(R0)))
            result = values.get(name, 0)
            if name == fault:
                result = 0 if name in values else -errno.EIO
            cpu.reg_write(R0, result & 0xffffffff)
            cpu.reg_write(PC, cpu.reg_read(LR))

        cpu.hook_add(UC_HOOK_CODE, hook)
        cpu.reg_write(SP, 0x9ff00)
        cpu.reg_write(R0, func)
        cpu.reg_write(LR, done)
        cpu.emu_start(self.sym["rtw_drv_init"], done, count=5000)
        self.assertEqual(cpu.reg_read(PC), done)
        self.assertEqual(cpu.reg_read(R0), (-errno.ENODEV if fault else 0) & 0xffffffff)
        stages = self.stages
        attempted = stages[:stages.index(fault) + 1] if fault else stages
        self.assertEqual(tuple(name for name, _ in calls if name in stages), attempted)
        release = {"unregister_netdev", "wiphy_unregister", "kfree", "wiphy_free",
                   "rtw_free_drv_sw", "vfree", "free_netdev", "sdio_deinit", "devobj_deinit"}
        expected = []
        if fault:
            succeeded = attempted[:-1]
            if "register_netdev" in succeeded:
                expected.append(("unregister_netdev", net))
            if "wiphy_register" in succeeded:
                expected.append(("wiphy_unregister", phy))
            if "wiphy_new_nm" in succeeded:
                expected.extend([("kfree", band if "band" in succeeded else 0), ("wiphy_free", phy)])
            if "wdev" in succeeded:
                expected.append(("kfree", wdev))
            expected.extend([("rtw_free_drv_sw", adapter), ("vfree", adapter), ("free_netdev", net),
                             ("sdio_deinit", bus), ("devobj_deinit", bus)])
        self.assertEqual([call for call in calls if call[0] in release], expected)
        self.assertEqual(cpu.mem_read(func + 0x48, 4), struct.pack("<I", 0 if fault else bus))

    def test_registration(self):
        for fault in (*self.stages, None):
            with self.subTest(fault=fault):
                self.replay(fault)
