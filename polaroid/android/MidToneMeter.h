#pragma once

#include <stdint.h>

// VM only. The mono WebM fixture should reach both 44.1 kHz PCM16 channels.
// Keep two DFT bins and total energy, never samples from the output stream.
class MidToneMeter {
public:
    enum class Tone { Pending, Silence, Other, Low, High };

    Tone push(int16_t left, int16_t right) {
        const int32_t sum = left + right;
        energy += int64_t(left) * left + int64_t(right) * right;
        // Q28 cosine and sine of 2*pi*f/44100. Each block contains 44 or 88 cycles.
        low.add(sum, 267908159, 16817031);
        high.add(sum, 266328338, 33567994);
        if (++frames != block) return Tone::Pending;

        // A pure same-phase tone in both channels gives power = block * energy.
        // Even at full scale, block * energy < 2^56 and each projected
        // component is bounded by 65536 * block plus rounding (< 2^29).
        const int64_t total = block * energy;
        const int64_t a = low.power();
        const int64_t b = high.power();
        *this = MidToneMeter{};
        if (total == 0) return Tone::Silence;
        // Require 90% coherence and less than 1% in the opposite bin.
        if (a >= total * 9 / 10 && b <= total / 100) return Tone::Low;
        if (b >= total * 9 / 10 && a <= total / 100) return Tone::High;
        return Tone::Other;
    }

private:
    static constexpr int block = 4410;
    struct Bin {
        static constexpr int32_t scale = 1 << 28;
        int32_t x = scale, y = 0;
        int64_t real = 0, imag = 0;

        void add(int32_t sample, int32_t c, int32_t s) {
            real += int64_t(sample) * x;
            imag += int64_t(sample) * y;
            const auto next = static_cast<int32_t>((int64_t(x) * c - int64_t(y) * s) / scale);
            y = static_cast<int32_t>((int64_t(y) * c + int64_t(x) * s) / scale);
            x = next;
        }

        int64_t power() const {
            const int64_t r = real / scale;
            const int64_t i = imag / scale;
            return r * r + i * i;
        }
    };
    int frames = 0;
    int64_t energy = 0;
    Bin low, high;
};
