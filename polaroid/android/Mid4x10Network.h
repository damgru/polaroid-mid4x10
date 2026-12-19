#pragma once

#include <cstdint>
#include <BpfSyscallWrappers.h>

namespace android::bpf {

inline bool mid4x10MapsReady() {
    // As in netbpfload, use two slots so index 1 tests non-zero offset handling.
    unique_fd map(createMap(BPF_MAP_TYPE_ARRAY, sizeof(uint32_t), sizeof(uint64_t), 2, 0));
    if (map.get() < 0 || bpfGetFdKeySize(map) != 4 || bpfGetFdValueSize(map) != 8) return false;
    int id = bpfGetFdMapId(map);
    if (id <= 0 || bpfGetNextMapId(id - 1) != static_cast<uint32_t>(id)) return false;
    for (uint32_t key = 0; key < 2; ++key) {
        uint64_t value = 0x1234567800000000ULL + key;
        if (writeToMapEntry(map, &key, &value, BPF_ANY)) return false;
    }
    for (uint32_t key = 0; key < 2; ++key) {
        uint64_t value = 0;
        if (findMapEntry(map, &key, &value) || value != 0x1234567800000000ULL + key) return false;
    }
    return true;
}

}  // namespace android::bpf
