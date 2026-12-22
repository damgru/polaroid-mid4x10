"""Compile the virtual DW-MMC IRQ logic and exercise command/data ordering."""
import json
import os
import re
import select
import socket
import time
from pathlib import Path
import subprocess
import tempfile
import unittest


class DwIrqTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("DW_IRQ_LOGS"), "needs dual DW USB guest consoles")
    def test_dual_irq_until_surfaceflinger(self):
        from monitor_slot import check_dual_monitor, verify_slot_boot
        import sd_guard

        folder = Path(os.environ["DW_IRQ_LOGS"])
        normal = (folder / "guest.log").read_bytes()
        secure = (folder / "tee.log").read_bytes()
        check_dual_monitor(normal, secure)
        sd_guard.verify(normal, accepted=True, live=True)
        verify_slot_boot(normal, secure, dw_card=True, usb=True)
        end = normal.index(b"started service 'surfaceflinger' has pid ")
        warning = b"dwmmc_rockchip 10214000.mmc: Unexpected interrupt latency"
        self.assertEqual(normal.count(warning, 0, end), 0, "delayed DW command interrupts")

    @unittest.skipUnless(os.getenv("DW_MUX_QEMU"), "needs the patched QEMU system emulator")
    def test_command_gate(self):
        # Paused CPU, synthetic sparse card. Issue CMD0 via the real MMIO dispatch.
        from ram.rockchip_boot import monitor_env
        binary = Path(os.environ["DW_MUX_QEMU"]).resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            with open(Path(tmp) / "card.raw", "xb") as card:
                card.truncate(4 << 30)
            cmd = [binary, "-machine", "virt,secure=on,gic-version=2,highmem=off", "-cpu", "cortex-a7",
                   "-m", "1024", "-nodefaults", "-nic", "none", "-display", "none", "-monitor", "none",
                   "-S", "-qtest", "stdio", "-qtest-log", os.devnull]
            media = ["-drive", "if=none,id=sys,format=raw,snapshot=on,file=card.raw",
                     "-device", "sd-card,bus=mid-sd,drive=sys"]
            for present, strict in ((False, False), (True, False), (True, True)):
                env = monitor_env(binary)
                env["MID4X10_SD_MUX"] = str(int(strict))
                if not present:
                    del env["MID4X10_CARD"]
                    env["MID4X10_EMPTY_SLOT"] = "1"
                with self.subTest(present=present, strict=strict), subprocess.Popen(
                        cmd + (media if present else []), cwd=tmp, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        bufsize=0) as vm:
                    try:
                        self.probe_gpio_and_cmd0(vm, present, strict)
                    finally:
                        vm.terminate()
                        try:
                            vm.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            vm.kill()
                            raise

    def registers(self, vm):
        def access(address, value=None):
            request = f"readl {address:#x}" if value is None else f"writel {address:#x} {value:#x}"
            vm.stdin.write((request + "\n").encode())
            self.assertTrue(select.select([vm.stdout], [], [], 5)[0], request)
            reply = vm.stdout.readline().split()
            self.assertEqual(reply[:1], [b"OK"], request)
            if value is None:
                return int(reply[1], 16)

        return access

    def probe_gpio_and_cmd0(self, vm, present, strict):
        access = self.registers(vm)
        # GPIO2_B2 (KEY_POWER) and GPIO2_A3 (card detect) are active low.
        pins = access(0x20084050)
        self.assertTrue(pins & (1 << 10), "power key held at reset")
        self.assertEqual(bool(pins & (1 << 3)), not present)
        if not present:
            return

        def cmd0(expected):
            access(0x10214044, 0xffffffff)
            access(0x1021402c, 0x80000000)
            self.assertEqual(access(0x10214044), expected)

        done, timeout = 4, 0x100
        if not strict:
            cmd0(done)
            return
        self.assertEqual(access(0x200080bc), 0x1000)
        self.assertEqual(access(0x200080c0), 0xa0)
        access(0x10214004, 1)
        access(0x10214010, 1)
        cmd0(timeout)
        access(0x200080bc, 0xc0004000)
        self.assertEqual(access(0x200080bc), 0x5000)
        cmd0(timeout)
        access(0x200080c0, 0x0fff0555)
        cmd0(done)
        for reg in (0x10214004, 0x10214010):
            access(reg, 0)
            cmd0(timeout)
            access(reg, 1)
            cmd0(done)

    @unittest.skipUnless(os.getenv("DW_KEY_QEMU"), "requires the RK3126 GPIO key model")
    def test_power_key_bank_irq(self):
        from ram.rockchip_boot import monitor_env
        binary = Path(os.environ["DW_KEY_QEMU"]).resolve(strict=True)
        env = monitor_env(binary)
        env["MID4X10_POWER_KEY"] = "1"
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            # No disk or OS. Spin in ARM state while the 100 ms key timer runs.
            (Path(tmp) / "spin").write_bytes(bytes.fromhex("feffffea"))
            cmd = [binary, "-machine", "virt,secure=off,gic-version=2,highmem=off", "-cpu", "cortex-a7",
                   "-m", "1024", "-nodefaults", "-nic", "none", "-display", "none", "-monitor", "none",
                   "-S", "-qtest", "stdio", "-qtest-log", os.devnull, "-bios", "spin",
                   "-qmp", "unix:qmp,server=on,wait=off"]
            with subprocess.Popen(cmd, cwd=tmp, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  bufsize=0) as vm:
                try:
                    access = self.registers(vm)
                    self.assertEqual(access(0x20084050), 1 << 10)
                    with socket.socket(socket.AF_UNIX) as sock:
                        sock.settimeout(5)
                        sock.connect(str(Path(tmp) / "qmp"))
                        with sock.makefile("rb") as stream:
                            self.assertIn("QMP", json.loads(stream.readline()))
                            self.exercise_key(access, sock, stream)
                finally:
                    vm.terminate()
                    try:
                        vm.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        vm.kill()
                        raise

    def exercise_key(self, access, sock, stream):
        def command(name):
            sock.sendall(json.dumps({"execute": name}).encode() + b"\n")
            for _ in range(32):
                reply = json.loads(stream.readline())
                if "event" not in reply:
                    self.assertIn("return", reply)
                    return
            self.fail("missing QMP response")

        bank, key = 0x20084000, 1 << 10
        # SPI 38 maps to INTID 70, bit 6 in GICD_ISPENDR2. The qtest
        # reader uses nonsecure transactions, hence secure=off above.
        def check(high, raw, pending):
            until = time.monotonic() + 3
            while access(bank + 0x50) != high and time.monotonic() < until:
                time.sleep(0.01)
            self.assertEqual(access(bank + 0x50), high)
            self.assertEqual(access(bank + 0x44), raw)
            self.assertEqual(access(bank + 0x40), pending)
            self.assertEqual(access(0x10139208) & 64, 64 if pending else 0)

        command("qmp_capabilities")
        access(0x10139108, 64)
        access(bank + 0x30, key)
        check(key, 0, 0)
        command("system_powerdown")
        check(0, key, 0)
        access(bank + 0x34, 0xffffffff ^ key)
        check(0, key, key)
        access(bank + 0x4c, key)
        check(0, key, key)
        # Match the polarity reversal in Linux rockchip_irq_demux.
        access(bank + 0x3c, key)
        check(0, 0, 0)
        command("cont")
        check(key, key, key)
        command("stop")
        access(bank + 0x3c, 0)
        check(key, 0, 0)

    @unittest.skipUnless(os.getenv("DW_MUX_TRACES"), "needs the four private SD guard write traces")
    def test_sd_linux_handoff(self):
        writes = re.compile(rb"memory_region_ops_write cpu 0 mr 0x[0-9a-f]+ addr (0x[0-9a-f]+) "
                            rb"value (0x[0-9a-f]+) size 4 name '(mid4x10-sd(?:-mux)?)'")
        for case in ("wrong-medium", "wrong-uuid", "wrong-card", "short-data"):
            with self.subTest(case=case):
                mux = {0x200080bc: 0x1000, 0x200080c0: 0xa0}
                power = clock = width = arg = 0
                commands = []
                path = Path(os.environ["DW_MUX_TRACES"]) / (case + ".trace")
                with path.open("rb") as trace:
                    for line in trace:
                        if b"name 'mid4x10-sd" not in line:
                            continue
                        entry = writes.fullmatch(line.rstrip())
                        self.assertIsNotNone(entry)
                        address, value = (int(entry[i], 16) for i in (1, 2))
                        if entry[3] == b"mid4x10-sd-mux":
                            mask = value >> 16
                            if address == 0x200080bc:
                                self.assertEqual(mask & 0x3000, 0, "power pin remuxed")
                            mux[address] = (mux[address] & ~mask) | (value & mask)
                        elif address == 0x10214004:
                            power = value
                        elif address == 0x10214010:
                            clock = value
                        elif address == 0x10214018:
                            width = value
                        elif address == 0x10214028:
                            arg = value
                        elif address == 0x1021402c and value & (1 << 31) and not value & (1 << 21):
                            self.assertEqual(mux, {0x200080bc: 0x5000, 0x200080c0: 0x555})
                            self.assertTrue(power & clock & 1)
                            commands.append((value & 63, arg))
                            if value & 63 == 18:
                                self.assertEqual(width, 1)
                                self.assertTrue(value & (1 << 9))
                                break
                self.assertEqual(commands[:2], [(0, 0), (8, 0x1aa)])
                self.assertEqual(commands[-1][0], 18)

    def test_command_before_fifo(self):
        patch = Path(__file__).with_name("qemu-10.2.1-gic.patch").read_text()
        added = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))
        code = added[added.index("typedef struct MidSD"):added.index("static void mid4x10_cmd")]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "probe"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-x", "c",
                            "-", "-o", exe], input=HEADER + code + CASES, text=True, check=True)
            subprocess.run([exe], check=True)


HEADER = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef struct SDBus SDBus;
typedef bool *qemu_irq;
static void qemu_set_irq(qemu_irq irq, int level) { *irq = level; }
"""

CASES = r"""
static void check_pins(void) {
    MidSD s = {0};
    uint32_t mux[] = {0x1000, 0x00a0};
    uint32_t read = 0xa0002352, write = 0xa0002759;
    assert(mid4x10_sd_ready(&s, read)); /* original profile */
    s.mux = mux;
    s.regs[0x04 / 4] = 1;
    s.regs[0x10 / 4] = 0x10001;
    assert(!mid4x10_sd_ready(&s, 0));
    mux[0] |= 0x4000;
    assert(!mid4x10_sd_ready(&s, 0)); /* no CLK */
    mux[1] |= 1;
    assert(mid4x10_sd_ready(&s, 0));
    assert(!mid4x10_sd_ready(&s, read)); /* UART2 owns DAT0 */
    mux[1] = 0x11;
    assert(mid4x10_sd_ready(&s, read));
    s.regs[0x18 / 4] = 1;
    assert(!mid4x10_sd_ready(&s, read));
    mux[1] = 0x555;
    for (int bit = 4; bit <= 10; bit += 2) {
        mux[1] ^= 1U << bit;
        assert(!mid4x10_sd_ready(&s, read));
        assert(!mid4x10_sd_ready(&s, write));
        mux[1] ^= 1U << bit;
    }
    mux[0] = 0x4000; /* no assumption about B6 */
    assert(mid4x10_sd_ready(&s, read) && mid4x10_sd_ready(&s, write));
    mux[0] = 0x1000;
    assert(!mid4x10_sd_ready(&s, read));
    mux[0] = 0x5000;
    s.regs[0x18 / 4] = 1 << 16;
    assert(!mid4x10_sd_ready(&s, read));
    s.regs[0x18 / 4] = 1;
    s.regs[0x04 / 4] = 0;
    assert(!mid4x10_sd_ready(&s, read));
    s.regs[0x04 / 4] = 1;
    s.regs[0x10 / 4] = 0x10000;
    assert(!mid4x10_sd_ready(&s, read));
}

int main(void) {
    check_pins();
    for (int write = 0; write <= 1; ++write) {
        bool level = false;
        MidSD s = { .remaining = 512, .writing = write, .irq = &level };
        uint32_t *r = s.regs;
        uint32_t fifo = write ? MID_TX : MID_RX;
        r[MID_CTRL / 4] = 16;
        r[MID_MASK / 4] = MID_DONE | MID_RX | MID_TX | MID_DATA_END;
        r[MID_RAW / 4] = MID_DONE;
        mid4x10_irq(&s);
        assert(level && r[MID_PENDING / 4] == MID_DONE);
        r[MID_RAW / 4] &= ~MID_DONE;
        mid4x10_irq(&s);
        assert(level && r[MID_PENDING / 4] == fifo);
        s.remaining = 0;
        r[MID_RAW / 4] |= MID_DATA_END;
        mid4x10_irq(&s);
        assert(level && r[MID_PENDING / 4] == MID_DATA_END);
        r[MID_RAW / 4] &= ~MID_DATA_END;
        mid4x10_irq(&s);
        assert(!level && !r[MID_PENDING / 4]);

        /* A masked command must not starve a data-only interrupt. */
        s.remaining = 512;
        r[MID_RAW / 4] = MID_DONE;
        r[MID_MASK / 4] &= ~MID_DONE;
        mid4x10_irq(&s);
        assert(level && r[MID_PENDING / 4] == fifo);
        assert(r[MID_RAW / 4] == (MID_DONE | fifo));
        r[MID_CTRL / 4] = 0;
        mid4x10_irq(&s);
        assert(!level);

        bool stopped = false;
        s.dma_stop = &stopped;
        mid4x10_irq(&s);
        assert(stopped); /* PIO */
        r[MID_CTRL / 4] = 32;
        s.remaining = 0;
        mid4x10_irq(&s);
        assert(stopped); /* DMA armed before the data command */
        s.remaining = 64;
        mid4x10_irq(&s);
        assert(!stopped);
        s.remaining = 0;
        mid4x10_irq(&s);
        assert(stopped);
    }
}
"""
