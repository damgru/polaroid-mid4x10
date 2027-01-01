#pragma once

#include <cstring>
#include <memory>
#include <tinyalsa/mixer.h>

namespace aidl::android::hardware::audio::core::primary {

// One instance per primary stream, serialized by StreamPrimary::mLock.
// RK3126 MID mode powers each direction via its own mixer enum.
class Mid4x10Playback {
  public:
    enum class Path { Off, Speaker, Headphones, MainMic, Failed };

    bool select(Path next) {
        if (next == Path::Failed) return false;
        if (!mRunning) {
            mRequested = next;
            return true;
        }
        if (next == mRequested) return resumeRoute();
        mRequested = apply(next) ? next : Path::Failed;
        return mRequested != Path::Failed;
    }

    bool start() {
        if (mRequested == Path::Failed) {
            stop();
            return false;
        }
        if (mRunning) return resumeRoute();
        mRunning = apply(mRequested);
        return mRunning;
    }

    bool stop() {
        mRunning = false;
        return release();
    }

    ~Mid4x10Playback() { stop(); }

  private:
    static const char* activeLabel(Path path) {
        return path == Path::MainMic ? "Main Mic" : (path == Path::Speaker ? "SPK" : "HP_NO_MIC");
    }

    bool resumeRoute() {
        if (!mControl) return true;  // Off or a non-MID card.
        const char* label = activeLabel(mRequested);
        const char* current = readLabel();
        if (current && std::strcmp(current, label) == 0) return true;
        // A codec reset can clear a running stream's path. Never overwrite
        // a different route or a control whose value cannot be read.
        if (current && std::strcmp(current, mOffLabel) == 0) {
            if (write(label)) return true;
            stop();
            return false;
        }
        mControl = nullptr;
        mMixer.reset();
        mRunning = false;
        return false;
    }

    const char* readLabel() const {
        const int index = mixer_ctl_get_value(mControl, 0);
        if (index < 0 || static_cast<unsigned>(index) >= mixer_ctl_get_num_enums(mControl)) {
            return nullptr;
        }
        return mixer_ctl_get_enum_string(mControl, index);
    }

    bool matches(const char* label) const {
        const char* name = readLabel();
        return name && std::strcmp(name, label) == 0;
    }

    bool write(const char* label) {
        return mixer_ctl_set_enum_by_string(mControl, label) == 0 && matches(label);
    }

    bool release() {
        if (mControl) {
            // A different active label belongs to another route. An unreadable
            // control can indicate a codec fault requiring an explicit OFF.
            const char* current = readLabel();
            if ((!current || std::strcmp(current, mActiveLabel) == 0 ||
                 std::strcmp(current, mOffLabel) == 0) && !write(mOffLabel)) {
                return false;
            }
        }
        mControl = nullptr;
        mMixer.reset();
        return true;
    }

    bool apply(Path next) {
        if (!release()) return false;
        if (next == Path::Off) return true;
        mMixer.reset(mixer_open(0));
        if (!mMixer) return false;
        const char* name = mixer_get_name(mMixer.get());
        if (!name) return false;
        if (std::strcmp(name, "MID4X10") != 0) {
            mMixer.reset();  // Leave loopback and other cards alone.
            return true;
        }
        const bool capture = next == Path::MainMic;
        auto* ctl = mixer_get_ctl_by_name(mMixer.get(), capture ? "Capture MIC Path" : "Playback Path");
        if (!ctl || mixer_ctl_get_type(ctl) != MIXER_CTL_TYPE_ENUM ||
            mixer_ctl_get_num_values(ctl) != 1) return false;
        mControl = ctl;
        // Preserve the correct release label even if a live switch fails.
        mOffLabel = capture ? "MIC OFF" : "OFF";
        if (!matches(mOffLabel)) {
            mControl = nullptr;  // Never take over another user's active route.
            return false;
        }
        mActiveLabel = activeLabel(next);
        if (!write(mActiveLabel)) {
            release();
            return false;
        }
        return true;
    }

    Path mRequested = Path::Off;
    bool mRunning = false;
    std::unique_ptr<struct mixer, decltype(&mixer_close)> mMixer{nullptr, mixer_close};
    struct mixer_ctl* mControl = nullptr;
    const char* mOffLabel = nullptr;
    const char* mActiveLabel = nullptr;
};

}  // namespace aidl::android::hardware::audio::core::primary
