// Exercise the patched C decoders with synthetic direct-entry frames.
// Build with -no-pie so the fixture objects fit in ARM32 pointers.
#include <assert.h>
#include <stdint.h>
#include <string.h>

static int bpf_probe_read_user(void *out, int size, const void *from) {
    if (!from) return -1;
    memcpy(out, from, size);
    return 0;
}

static int bpf_probe_read_user_str(void *out, int size, const void *from) {
    return bpf_probe_read_user(out, size, from);
}

#define DEFINE_BPF_RINGBUF_EXT(name, type, ...) \
    static type name; \
    static type *bpf_##name##_reserve(void) { return &name; } \
    static void bpf_##name##_submit(const type *p) { assert(p == &name); ++submitted; }
#define DEFINE_BPF_PROG(section, owner, group, function) int function
#define LICENSE(...)
static unsigned submitted;
#include PROBE_SOURCE

static uint32_t words[16];
static struct pt_regs frame;
static struct {
    uint32_t header[4];
    char chars[8];
} text = {{0, 0, 8, 0}, "test"};

static uint32_t ref(const void *p) {
    assert((uintptr_t)p <= UINT32_MAX);
    return (uintptr_t)p;
}

int main(void) {
    frame.sp = ref(words);
    frame.pc = 0x11223344;
    frame.regs[0] = 0x1234;
    frame.regs[3] = 201;
#ifdef DISRUPTIVE
    static uint32_t intent[13], component[4];
    component[2] = component[3] = ref(&text);
    intent[5] = ref(component);
    words[4] = ref(intent);
    words[7] = 0x100000;
    words[8] = 2;
    words[14] = ref(&text);
    assert(BPF_KPROBE2(&frame) == 0 && submitted == 1);
    assert(BindServiceLocked_output_buf.error_code == 0);
    assert(BindServiceLocked_output_buf.bind_flags == 0x200100000LL);
    assert(!strcmp(BindServiceLocked_output_buf.calling_package, "test"));
    words[7] = 0;
    assert(BPF_KPROBE2(&frame) == 0 && submitted == 1);
    frame.regs[2] = ref(component);
    words[6] = ref(&text);
    assert(BPF_KPROBE3(&frame) == 0 && submitted == 2);
    assert(ComponentEnabledSetting_output_buf.new_state == 201);
    assert(!strcmp(ComponentEnabledSetting_output_buf.calling_package_name, "test"));
#else
    words[4] = 1;
    words[5] = 42;
    words[6] = 3;
    words[7] = 4;
    words[8] = 5;
    words[9] = ref(&text);
    words[10] = 202;
    assert(BPF_KPROBE3(&frame) == 0 && submitted == 1);
#ifdef ART_TEST
    const struct UpdateDeviceIdleTempAllowlistRecord *record = &output_buf_aot;
    frame.regs[3] = ref(&text);
    words[9] = -1;
    words[10] = 19;
    words[13] = 20;
    words[14] = 1;
    assert(BPF_KPROBE11(&frame) == 0 && submitted == 2);
    assert(output_buf_jit.method_identifier == frame.pc && output_buf_jit.x0 == 0x1234);
    assert(output_buf_jit.request_code == -1 && output_buf_jit.start_flags == 19);
    assert(output_buf_jit.user_id == 20 && output_buf_jit.validate_incoming_user == 1);
    assert(!strcmp(output_buf_jit.calling_package, "test"));
#else
    const struct UpdateDeviceIdleTempAllowlistRecord *record = &update_device_idle_temp_allowlist_records;
#endif
    assert(record->method_identifier == frame.pc && record->changing_uid == 201);
    assert(record->adding && record->duration_ms == 0x30000002aLL);
    assert(record->type == 4 && record->reason_code == 5);
    assert(!strcmp(record->reason, "test") && record->calling_uid == 202);
#endif
}
