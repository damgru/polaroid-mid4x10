#pragma once

#include <stddef.h>
#include <stdint.h>

// Disposable 44.1 kHz VM mixer. Bucket decisions by the output frame
// cursor before mixing. Do not retain client samples or log under its lock.
struct MidFeed {
    struct Bucket {
        unsigned mixed = 0, shortMix = 0, empty = 0, partial = 0;
    };
    static constexpr unsigned seconds = 6;
    Bucket buckets[seconds]{};
    int port = 0;
    uint32_t rate = 0;

    void observe(unsigned frames, int id, uint32_t sampleRate, size_t ready,
                 size_t desired, bool mixed) {
        const unsigned index = frames / 44100;
        if (index >= seconds) return;
        if (id <= 0 || !sampleRate || (port && (port != id || rate != sampleRate))) {
            port = -1;  // Ambiguous interval, never attribute it to the last client.
            return;
        }
        port = id;
        rate = sampleRate;
        auto& b = buckets[index];
        if (mixed) {
            ++b.mixed;
            if (ready < desired) ++b.shortMix;
        } else if (ready == 0) {
            ++b.empty;
        } else {
            ++b.partial;
        }
    }
};
