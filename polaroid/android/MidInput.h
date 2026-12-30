#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// VM only. Inspect the first six seconds of consumed AudioTrack PCM before
// returning its shared buffer. Keep counts and positions, never the samples.
struct MidInput {
    static constexpr unsigned block = 4800;
    static constexpr unsigned limit = block * 60;
    int port = 0;
    unsigned channels = 0, bytes = 0, frames = 0;
    unsigned first = limit, last = limit, longest = 0;
    uint64_t blocks = 0;

    void accept(int id, unsigned rate, unsigned count, unsigned width,
                const void* raw, size_t length) {
        if (!length || frames == limit || port < 0) return;
        if (!raw || id <= 0 || rate != 48000 || (count != 1 && count != 2) ||
            (width != 2 && width != 4) ||
            (port && (id != port || count != channels || width != bytes))) {
            port = -1;
            return;
        }
        port = id;
        channels = count;
        bytes = width;
        const auto* src = static_cast<const uint8_t*>(raw);
        while (length && frames < limit) {
            --length;
            uint32_t signal = 0;
            for (unsigned c = 0; c < count; ++c, src += width) {
                if (width == 2) {
                    uint16_t pcm;
                    memcpy(&pcm, src, sizeof(pcm));
                    signal |= pcm;
                } else {
                    uint32_t bits;
                    memcpy(&bits, src, sizeof(bits));
                    // IEEE float negative zero is silence too.
                    signal |= bits & 0x7fffffffU;
                }
            }
            if (signal) {
                if (first == limit) first = frames;
                else if (frames - last - 1 > longest) longest = frames - last - 1;
                last = frames;
            }
            ++frames;
            if (frames % block == 0 && (last == limit || last < frames - block)) {
                blocks |= uint64_t{1} << (frames / block - 1);
            }
        }
    }
};

// Both translation units use the same local mixer thread instance.
inline thread_local MidInput midInput;
