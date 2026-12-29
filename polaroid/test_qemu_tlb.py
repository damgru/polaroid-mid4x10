"""Compile the VM-only TLB decision from the ARM SMP kernel patch."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class TlbRangeTest(unittest.TestCase):
    def test_machine_and_range(self):
        patch = Path(__file__).with_name("kernel") / "mid4x10-qemu-tlb.patch"
        lines = patch.read_text().splitlines()
        start = lines.index("+static bool mid4x10_virt_tlb __ro_after_init;")
        code = "\n".join(line[1:] for line in lines[start:])
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "dispatch"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-x", "c", "-", "-o", binary],
                           input=HEADER + code + CASES, text=True, check=True)
            subprocess.run([binary], check=True)


HEADER = r"""
#include <assert.h>
#include <limits.h>
#include <stdbool.h>
#include <string.h>
#define PAGE_SIZE 4096UL
#define __ro_after_init
#define __init
#define WRITE_ONCE(k,v) ((k) = (v))
#define READ_ONCE(k) (k)
#define early_initcall(fn)
#define pr_info(msg) ((void)0)
static unsigned machine, full, ranges;
static bool of_machine_is_compatible(const char *id) {
    if (!strcmp(id, "linux,dummy-virt")) return machine & 1;
    if (!strcmp(id, "polaroid,midb147pce51")) return machine & 2;
    return false;
}
static void flush_tlb_all(void) { full++; }
"""

CASES = r"""
    ranges++;
}
int main(void) {
    for (machine = 0; machine <= 3; machine++) {
        full = ranges = 0;
        mid4x10_virt_tlb = false;
        flush_tlb_kernel_range(0, ULONG_MAX);
        assert(full == 0 && ranges == 1);
        assert(mid4x10_virt_tlb_init() == 0);
        unsigned long start = 0xc0000000UL;
        flush_tlb_kernel_range(start, start + 256 * PAGE_SIZE - 1);
        flush_tlb_kernel_range(start, start);
        flush_tlb_kernel_range(start, 0);
        assert(full == 0 && ranges == 4);
        flush_tlb_kernel_range(start, start + 256 * PAGE_SIZE);
        flush_tlb_kernel_range(0xdf4ea000UL, 0xf235b000UL);
        assert(full == (machine == 3 ? 2 : 0));
        assert(full + ranges == 6);
    }
    return 0;
}
"""
