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


class TlbTimingTest(unittest.TestCase):
    def test_guest_output(self):
        from compare_tlb import MARKER, samples
        prefix = (b"[ 0.000] Linux version 7.3.9\r\n"
                  b"[ 0.110] smp: Brought up 1 node, 4 CPUs\r\n")
        rows = b"".join(f"[ 1.0] MID4X10-unmap run={i} pages={pages} checked=4 us={i + 1}\r\n".encode()
                        for i, pages in enumerate((64, 1024, 1024, 1024)))
        end = b"MID4X10-unmap PASS\r\n[ 1.1] reboot: Restarting system\r\n"
        log = prefix + rows + end
        trial = MARKER + b"\n" + log
        self.assertEqual(samples(log, False), [1, 2, 3, 4])
        self.assertEqual(samples(trial, True), [1, 2, 3, 4])
        with self.assertRaises(ValueError):
            samples(trial, False)
        for bad in (log, trial * 2, trial.replace(b"checked=4", b"checked=3", 1),
                    trial.replace(b"4 CPUs", b"2 CPUs"), trial.replace(b"run=1", b"run=3"),
                    trial.replace(b"us=1", b"us=0"), trial.replace(b"pages=1024", b"pages=64"),
                    trial.replace(b"PASS", b"FAIL"), trial.replace(end, b""),
                    trial.replace(rows, rows * 2), trial.replace(b"Restarting", b"Powering"),
                    trial + b"rcu: INFO: rcu_sched detected expedited stalls on CPUs/tasks:",
                    trial + b"Kernel panic"):
            with self.subTest(tail=bad[-45:]), self.assertRaises(ValueError):
                samples(bad, True)

    def test_heap_requires_kernel_limit_in_both_profiles(self):
        from compare_tlb import MARKER, USER_MARKER, samples
        rows = b"".join(f"MID4X10-heap-test run={i} pages={pages} checked=4 us={i + 1}\n".encode()
                        for i, pages in enumerate((64, 1024, 1024, 1024)))
        control = (b"[ 0.000] Linux version 7.3.9\n[ 0.100] " + MARKER +
                   b"\n[ 0.111] smp: Brought up 1 node, 4 CPUs\n" + rows +
                   b"MID4X10-heap-test PASS\n[ 1.111] reboot: Restarting system\n")
        trial = control.replace(MARKER, USER_MARKER + b"\n[ 0.101] " + MARKER)
        for log, profile in ((control, False), (trial, True)):
            self.assertEqual(samples(log, profile, heap=True), [1, 2, 3, 4])
            with self.assertRaises(ValueError):
                samples(log, not profile, heap=True)
            with self.assertRaises(ValueError):
                samples(log, profile)
            for bad in (log.replace(MARKER, b""), log.replace(b"checked=4", b"checked=3"),
                        log.replace(b"heap-test", b"unmap"), log.replace(b"PASS", b"FAIL")):
                with self.assertRaises(ValueError):
                    samples(bad, profile, heap=True)
