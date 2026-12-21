"""Compile the virtual DW-MMC IRQ logic and exercise command/data ordering."""
import os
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
int main(void) {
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
