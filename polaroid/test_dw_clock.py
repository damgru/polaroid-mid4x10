"""Run the board SD timer1 callbacks with a controlled QEMU virtual clock."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class TimerTest(unittest.TestCase):
    def test_downcounter(self):
        patch = Path(__file__).with_name("qemu-10.2.1-gic.patch").read_text()
        added = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))
        code = added[added.index("typedef struct MidClock"):added.index("static const MemoryRegionOps mid_clock_ops")]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "clock"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                           input=HEADER + code + CASES, text=True, check=True)
            subprocess.run([exe], cwd=tmp, check=True)


HEADER = r"""
#include <assert.h>
#include <stdint.h>
typedef uint64_t hwaddr;
#define QEMU_CLOCK_VIRTUAL 1
static int64_t now;
static int64_t qemu_clock_get_ns(int source) {
    assert(source == QEMU_CLOCK_VIRTUAL);
    return now;
}
static uint64_t muldiv64(uint64_t a, uint32_t b, uint32_t c) {
    return (__uint128_t)a * b / c;
}
"""

CASES = r"""
int main(void) {
    MidClock s = {0};
    mid_clock_write(&s, 0, UINT32_MAX, 4);
    mid_clock_write(&s, 4, 0, 4);
    now = 123456789;
    assert(mid_clock_read(&s, 8, 4) == UINT32_MAX);
    mid_clock_write(&s, 0x10, 1, 4);
    now += 41;
    assert(mid_clock_read(&s, 8, 4) == UINT32_MAX);
    now++;
    assert(mid_clock_read(&s, 8, 4) == UINT32_MAX - 1);
    mid_clock_write(&s, 0x10, 1, 4);
    now = s.start + 10000000;
    assert(mid_clock_read(&s, 8, 4) == UINT32_MAX - 240000);
    now = s.start + INT64_C(178956970666);
    assert(mid_clock_read(&s, 8, 4) == 0);
    now++;
    assert(mid_clock_read(&s, 8, 4) == UINT32_MAX);
    mid_clock_write(&s, 0x10, 0, 4);
    now += 1000;
    mid_clock_write(&s, 0x10, 1, 4);
    now += 1000;
    assert(mid_clock_read(&s, 8, 4) == UINT32_MAX - 24);
    assert(mid_clock_read(&s, 0xc, 4) == 0);
}
"""
