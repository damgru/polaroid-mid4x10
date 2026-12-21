"""Exercise the diagnostic's result handling with synthetic reads only."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("cc"), "requires a C compiler")
class JitterTest(unittest.TestCase):
    def test_exact_reads_and_errors(self):
        src = Path(__file__).resolve().parent / "ram/stock_jitter.c"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "jitterentropy.h").write_text(r"""
#include <stdlib.h>
#include <string.h>
#define JENT_DISABLE_INTERNAL_TIMER 16
#define JENT_FORCE_FIPS 32
struct rand_data { int reads; };
static struct rand_data collector;
int __real_mlock(const void *p, size_t n) { abort(); }
int jent_entropy_init_ex(unsigned int osr, unsigned int flags) {
    if (osr != 3 || flags != 48) abort();
    return getenv("INIT_ERROR") ? 12 : 0;
}
struct rand_data *jent_entropy_collector_alloc(unsigned int osr, unsigned int flags) {
    return getenv("ALLOC_ERROR") ? NULL : &collector;
}
int jent_read_entropy(struct rand_data *state, char *buf, size_t len) {
    if (len != 192 || state->reads >= 2) abort();
    if (state->reads)
        for (size_t i = 0; i < len; ++i) if (buf[i]) abort();
    memset(buf, 'Z', len);
    if (++state->reads == 1) return getenv("SHORT") ? 191 : 192;
    return getenv("READ_ERROR") ? -3 : 192;
}
void jent_entropy_collector_free(struct rand_data *state) {
    if (state->reads != (getenv("SHORT") ? 1 : 2)) abort();
}
""")
            harness = work / "test.c"
            harness.write_text('#include "stock_jitter.c"\nint main(void) { _start(); }\n')
            binary = work / "probe"
            subprocess.run(["cc", "-D_start=probe_entry", "-DMEMORY_FLAGS=0",
                            "-I", work, "-I", src.parent, harness, "-o", binary], check=True)
            for env, status, pattern in (
                ({}, 0, r"jitter init_ms=\d+ first_ms=\d+ second_ms=\d+ bytes=2x192"),
                ({"INIT_ERROR": "1"}, 2, "jitter init error=12"),
                ({"ALLOC_ERROR": "1"}, 3, ""),
                ({"SHORT": "1"}, 5, "jitter read index=0 result=191"),
                ({"READ_ERROR": "1"}, 5, "jitter read index=1 result=-3"),
            ):
                with self.subTest(env=env):
                    result = subprocess.run([binary], env=env, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, status)
                    self.assertEqual(result.stderr, "")
                    self.assertRegex(result.stdout.strip(), "^" + pattern + "$")
