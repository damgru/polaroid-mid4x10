// QEMU only. Exercise the same UAPI as the Android Connectivity loader.
#include "../android/Mid4x10Network.h"
#ifdef NETWORK_RCU
#include <bpf/BpfUtils.h>
#include <stdio.h>
#endif

extern "C" int network_maps(void) {
    using namespace android::bpf;
    static_assert(sizeof(void*) == 4);
    if (!mid4x10MapsReady()) return false;
#ifdef NETWORK_RCU
    // Exercise the same socket lifecycle used by BpfNetMaps.swapActiveStatsMap.
    const int result = synchronizeKernelRCU();
    if (result) {
        dprintf(1, "synchronizeKernelRCU failed: %d\n", result);
        return false;
    }
    dprintf(1, "Android NetworkStats synchronizeKernelRCU returned 0\n");
#endif
    // Minimal pass-through egress hook on the disposable guest's cgroup.
    const bpf_insn pass[] = {
        {.code = BPF_ALU64 | BPF_MOV | BPF_K, .dst_reg = BPF_REG_0, .imm = 1},
        {.code = BPF_JMP | BPF_EXIT},
    };
    constexpr auto type = BPF_CGROUP_INET_EGRESS;
    unique_fd group(open("/sys/fs/cgroup", O_RDONLY | O_DIRECTORY | O_CLOEXEC));
    unique_fd prog(bpf(BPF_PROG_LOAD, {
        .prog_type = BPF_PROG_TYPE_CGROUP_SKB,
        .insn_cnt = sizeof(pass) / sizeof(*pass),
        .insns = ptr_to_u64(pass),
        .license = ptr_to_u64("GPL"),
        .expected_attach_type = type,
    }));
    if (group.get() < 0 || prog.get() < 0 || bpfGetFdJitProgLen(prog) <= 0) return false;
    int id = bpfGetFdProgId(prog);
    if (id <= 0 || attachProgram(type, prog, group, BPF_F_ALLOW_MULTI)) return false;
    bool matched = queryProgram(group, type) == id;
    return !detachSingleProgram(type, prog, group) && matched;
}
