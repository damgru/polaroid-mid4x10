"""Replay ARM32 Realtek firmware transfer with synthetic bytes and HCI replies."""
import os
from pathlib import Path
import re
import struct
import subprocess
import unittest


@unittest.skipUnless(os.getenv("BTRTL_ARM_OBJECT"), "needs the private Linux 7.3.9 btrtl object and Unicorn")
class BtrtlAckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        obj = Path(os.environ["BTRTL_ARM_OBJECT"])
        cls.code = subprocess.check_output(["llvm-objcopy", "-O", "binary", "-j", ".text", obj, "-"])
        cls.base = 0x10000
        symbols = subprocess.check_output(["llvm-nm", "-S", obj], text=True)
        offset, = re.findall(r"^([0-9a-f]+) [0-9a-f]+ t rtl_download_firmware$", symbols, re.M)
        cls.entry = cls.base + int(offset, 16)
        rel = subprocess.check_output(["llvm-objdump", "-r", obj], text=True)
        section = rel.split("RELOCATION RECORDS FOR [.text]:")[1].split("\n\n")[0]
        cls.calls = {cls.base + int(offset, 16): name for offset, name in re.findall(
            r"^([0-9a-f]+) R_ARM_(?:CALL|JUMP24)\s+(\S+)$", section, re.M)}

    def replay(self, length, *, echo_end=True, fault=None, at=None):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                      UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP)

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(0, 4096)  # unresolved kmalloc_caches
        cpu.mem_map(self.base, 0x20000)
        cpu.mem_write(self.base, self.code)
        hdev, cmd, skb, reply, done, data = range(0x20000, 0x26000, 4096)
        payload = bytes(i % 251 for i in range(length))
        cpu.mem_write(data, payload)
        # sk_buff.len and sk_buff.data in the pinned ARM kernel configuration.
        cpu.mem_write(skb + 0xac, struct.pack("<I", reply))
        count = length // 252 + 1
        sent = released = readbacks = allocations = frees = 0

        def step(vm, pc, size, user):
            nonlocal sent, released, readbacks, allocations, frees
            name = self.calls.get(pc)
            if not name:
                return
            a, b, c, d = (vm.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
            result = 0
            if name == "__kmalloc_cache_noprof":
                allocations += 1
                self.assertEqual(c, 253)
                result = cmd
            elif name == "memcpy":
                self.assertEqual((a, b, c), (cmd + 1, data + sent * 252, min(252, length - sent * 252)))
                vm.mem_write(a, bytes(vm.mem_read(b, c)))
                result = a
            elif name == "__hci_cmd_sync":
                self.assertEqual(sent, released)
                self.assertLess(sent, count)
                last = sent == count - 1
                # Realtek reserves zero for the first packet, then cycles 1..127.
                sequence = 0 if sent == 0 else (sent - 1) % 127 + 1
                index = sequence | (0x80 if last else 0)
                fragment = payload[sent * 252:(sent + 1) * 252]
                self.assertEqual((a, b, c, d), (hdev, 0xfc20, 1 + len(fragment), cmd))
                self.assertEqual(vm.mem_read(cmd, c), bytes([index]) + fragment)
                ack = index if echo_end else sequence
                status, size = 0, 2
                if sent == at:
                    if fault == "index":
                        ack ^= 1
                    elif fault == "early-end":
                        ack |= 0x80
                    elif fault == "status":
                        status = 1
                    elif fault == "short":
                        size = 1
                vm.mem_write(skb + 0x54, struct.pack("<I", size))
                vm.mem_write(reply, bytes([status, ack]))
                sent += 1
                result = skb
            elif name == "sk_skb_reason_drop":
                self.assertEqual(b, skb)
                released += 1
            elif name == "btrtl_read_local_version":
                self.assertEqual((a, sent, released), (hdev, count, count))
                readbacks += 1
                vm.mem_write(reply, bytes(9))
                result = skb
            elif name == "kfree":
                self.assertEqual((a, released), (cmd, sent + readbacks))
                frees += 1
            else:
                self.assertIn(name, ("bt_err", "bt_info"))
            vm.reg_write(UC_ARM_REG_R0, result)
            tail = (vm.mem_read(pc, 4)[3] & 15) == 10
            vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR) if tail else pc + 4)

        cpu.hook_add(UC_HOOK_CODE, step)
        cpu.reg_write(UC_ARM_REG_R0, hdev)
        cpu.reg_write(UC_ARM_REG_R1, data)
        cpu.reg_write(UC_ARM_REG_R2, length)
        cpu.reg_write(UC_ARM_REG_SP, 0x30000)
        cpu.reg_write(UC_ARM_REG_LR, done)
        cpu.emu_start(self.entry, done, count=20000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), done)
        self.assertEqual((allocations, frees), (1, 1))
        self.assertEqual(sent, count if at is None else at + 1)
        self.assertEqual(readbacks, int(at is None))
        self.assertEqual(released, sent + readbacks)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0 if at is None else (-5 & 0xffffffff))

    def test_vq0_download(self):
        for length in (22071, 24087):
            for echo in (False, True):
                with self.subTest(length=length, echo_end=echo):
                    self.replay(length, echo_end=echo)

    def test_sequence_wrap_and_empty_final_fragment(self):
        # The common helper also serves images larger than the VQ0 fixtures.
        for length in (127 * 252, 128 * 252, 129 * 252 + 1):
            for echo in (False, True):
                with self.subTest(length=length, echo_end=echo):
                    self.replay(length, echo_end=echo)
        for at in (127, 128, 129):
            with self.subTest(at=at):
                self.replay(129 * 252 + 1, fault="index", at=at)

    def test_vq0_rejected_ack(self):
        for length in (22071, 24087):
            count = length // 252 + 1
            for at in (0, count // 2, count - 1):
                faults = ("index", "status", "short")
                if at != count - 1:
                    faults += ("early-end",)
                for fault in faults:
                    with self.subTest(length=length, at=at, fault=fault):
                        self.replay(length, fault=fault, at=at)
