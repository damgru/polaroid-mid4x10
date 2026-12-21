// Diskless ARM EABI PID 1. Load only, never attach or pin the probes.
#include <asm/unistd.h>
#include <linux/bpf.h>
#include <linux/reboot.h>
#include "samples.h"

static long call(unsigned number, unsigned a, unsigned b, unsigned c)
{
    register unsigned r0 asm("r0") = a, r1 asm("r1") = b, r2 asm("r2") = c;
    register unsigned r7 asm("r7") = number;
    asm volatile("svc 0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory", "cc");
    return (long)r0;
}

static void print(const char *s)
{
    unsigned n = 0;
    while (s[n])
        n++;
    call(__NR_write, 1, (unsigned)s, n);
}

static char logbuf[32768];
static union bpf_attr attr;

static void check(unsigned map, const struct sample *sample)
{
    struct bpf_insn *insns = sample->insns;
    insns[sample->index].src_reg = BPF_PSEUDO_MAP_FD;
    insns[sample->index].imm = map;
    attr.prog_type = BPF_PROG_TYPE_KPROBE;
    attr.insn_cnt = sample->count;
    attr.insns = (unsigned)insns;
    attr.license = (unsigned)"GPL";
    attr.log_level = 1;
    attr.log_size = sizeof(logbuf);
    attr.log_buf = (unsigned)logbuf;
    logbuf[0] = 0;
    long fd = call(__NR_bpf, BPF_PROG_LOAD, (unsigned)&attr, sizeof(attr));
    if (fd < 0) {
        print(logbuf);
        print(sample->control ? "CONTROL rejected\n" : "FAIL rejected\n");
    } else {
        print(sample->control ? "FAIL control\n" : "ARM32 accepted\n");
        call(__NR_close, fd, 0, 0);
    }
}

void _start(void)
{
    static union bpf_attr ring = {.map_type = BPF_MAP_TYPE_RINGBUF, .max_entries = 4096};
    long fd = call(__NR_bpf, BPF_MAP_CREATE, (unsigned)&ring, sizeof(ring));
    if (fd >= 0) {
        for (unsigned i = 0; i < sizeof(samples) / sizeof(samples[0]); ++i)
            check(fd, &samples[i]);
    } else {
        print("FAIL map\n");
    }
    call(__NR_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2, LINUX_REBOOT_CMD_RESTART);
    for (;;) {}
}
