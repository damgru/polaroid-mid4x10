// Host-only tinyalsav2 substitute. No sound device is opened.
#include "Mid4x10Playback.h"

#include <cassert>
#include <cstring>
#include <string>
#include <vector>

using Route = aidl::android::hardware::audio::core::primary::Mid4x10Playback;
using Path = Route::Path;

struct mixer {} card;
struct mixer_ctl { bool capture; } playback{false}, capture{true};
static const char* cardName = "MID4X10";
static const char* playbackLabels[] = {"OFF", "RCV", "SPK", "HP", "HP_NO_MIC"};
static const char* captureLabels[] = {"MIC OFF", "Main Mic", "Hands Free Mic", "BT Sco Mic"};
static mixer_ctl_type type = MIXER_CTL_TYPE_ENUM;
static int playbackIndex = 0, captureIndex = 0, opened = 0;
static bool missingPlayback = false, missingCapture = false, stale = false, failPlaybackOff = false, failCaptureOff = false;
static std::vector<std::string> writes;

mixer* mixer_open(unsigned id) {
    assert(id == 0);
    ++opened;
    return &card;
}
void mixer_close(mixer* m) { assert(m == &card && opened > 0); --opened; }
const char* mixer_get_name(const mixer*) { return cardName; }
mixer_ctl* mixer_get_ctl_by_name(mixer*, const char* name) {
    assert(!std::strcmp(cardName, "MID4X10"));
    if (!std::strcmp(name, "Playback Path")) return missingPlayback ? nullptr : &playback;
    if (!std::strcmp(name, "Capture MIC Path")) return missingCapture ? nullptr : &capture;
    assert(false);
    return nullptr;
}
mixer_ctl_type mixer_ctl_get_type(const mixer_ctl*) { return type; }
unsigned mixer_ctl_get_num_values(const mixer_ctl*) { return 1; }
unsigned mixer_ctl_get_num_enums(const mixer_ctl* ctl) { return ctl->capture ? 4 : 5; }
int mixer_ctl_get_value(const mixer_ctl* ctl, unsigned id) {
    assert(id == 0);
    return ctl->capture ? captureIndex : playbackIndex;
}
const char* mixer_ctl_get_enum_string(mixer_ctl* ctl, unsigned n) {
    assert(n < mixer_ctl_get_num_enums(ctl));
    return ctl->capture ? captureLabels[n] : playbackLabels[n];
}
int mixer_ctl_set_enum_by_string(mixer_ctl* ctl, const char* name) {
    assert(opened > 0);
    writes.emplace_back(name);
    const char* const* labels = ctl->capture ? captureLabels : playbackLabels;
    const int count = ctl->capture ? 4 : 5;
    if ((ctl->capture && failCaptureOff && !std::strcmp(name, "MIC OFF")) ||
        (!ctl->capture && failPlaybackOff && !std::strcmp(name, "OFF"))) return -1;
    for (int i = 0; i < count; ++i) {
        if (!std::strcmp(name, labels[i])) {
            if (!stale) (ctl->capture ? captureIndex : playbackIndex) = i;
            return 0;
        }
    }
    return -1;
}

int main() {
    {
        Route route;
        assert(route.select(Path::Speaker) && !opened);
        assert(route.start() && route.start() && route.select(Path::Speaker));
        assert(route.select(Path::Headphones));
        assert(route.stop() && route.stop() && !opened);
        assert(route.start() && route.select(Path::Off) && !opened);
        assert(route.select(Path::Speaker));
    }
    assert((writes == std::vector<std::string>{"SPK", "OFF", "HP_NO_MIC", "OFF",
                                               "HP_NO_MIC", "OFF", "SPK", "OFF"}));
    writes.clear();
    {
        Route route;
        assert(route.start() && !opened);
        cardName = "Loopback";
        assert(route.select(Path::Speaker) && route.stop() && !opened);
        cardName = "MID4X10";
        missingPlayback = true;
        assert(!route.start() && route.stop());
        missingPlayback = false;
        type = MIXER_CTL_TYPE_INT;
        assert(!route.start() && route.stop());
        type = MIXER_CTL_TYPE_ENUM;
        for (int value : {-1, 4, 5}) {
            playbackIndex = value;
            assert(!route.start() && route.stop());
        }
        assert(writes.empty());
        playbackIndex = 0;
        stale = true;
        assert(!route.start() && !opened);
        assert((writes == std::vector<std::string>{"SPK", "OFF"}));
        stale = false;
        assert(route.start());
        failPlaybackOff = true;
        assert(!route.select(Path::Headphones));
        assert(writes.back() == "OFF" && playbackIndex == 2);
        failPlaybackOff = false;
        assert(route.select(Path::Headphones) && playbackIndex == 4);
        missingPlayback = true;
        assert(!route.select(Path::Speaker) && playbackIndex == 0);
        assert(!route.start() && !opened);
        missingPlayback = false;
        assert(route.select(Path::Headphones) && route.start() && playbackIndex == 4);
        assert(route.select(Path::Speaker) && playbackIndex == 2);
        missingPlayback = true;
        assert(!route.select(Path::Headphones));
        missingPlayback = false;
        assert(route.select(Path::Speaker) && playbackIndex == 2);
    }
    assert(!opened && playbackIndex == 0);
    writes.clear();
    {
        Route mic;
        assert(mic.select(Path::MainMic) && mic.start());
        assert(captureIndex == 1 && playbackIndex == 0);
        assert(mic.stop() && captureIndex == 0);
        assert(mic.start() && captureIndex == 1);
        assert(mic.stop());
    }
    assert((writes == std::vector<std::string>{"Main Mic", "MIC OFF", "Main Mic", "MIC OFF"}));
    writes.clear();
    captureIndex = 2;  // A different client owns the active microphone route.
    {
        Route mic;
        assert(mic.select(Path::MainMic) && !mic.start());
        assert(captureIndex == 2 && writes.empty());
    }
    captureIndex = 0;
    missingCapture = true;
    { Route mic; assert(mic.select(Path::MainMic) && !mic.start()); }
    missingCapture = false;
    assert(writes.empty() && !opened);
    {
        Route mic;
        assert(mic.select(Path::MainMic));
        cardName = "Loopback";
        assert(mic.start() && mic.stop() && writes.empty());
        cardName = "MID4X10";
        stale = true;
        assert(!mic.start() && !opened);
        assert((writes == std::vector<std::string>{"Main Mic", "MIC OFF"}));
        stale = false;
        assert(mic.start() && captureIndex == 1);
        failCaptureOff = true;
        assert(!mic.stop() && captureIndex == 1 && writes.back() == "MIC OFF");
        failCaptureOff = false;
        assert(mic.stop() && !opened && captureIndex == 0);
    }
    writes.clear();
    {
        Route playbackRoute, mic;
        assert(playbackRoute.select(Path::Speaker) && mic.select(Path::MainMic));
        assert(playbackRoute.start() && mic.start());
        assert(playbackIndex == 2 && captureIndex == 1);
        assert(mic.stop() && captureIndex == 0 && playbackIndex == 2);
        assert(playbackRoute.stop() && playbackIndex == 0);
    }
    writes.clear();
    {
        Route output, mic;
        assert(output.select(Path::Headphones) && output.start());
        assert(mic.select(Path::MainMic) && mic.start());
        // A successful MID suspend resets both hardware paths independently
        // of the stream state. Re-arm only on an explicit route request.
        playbackIndex = captureIndex = 0;
        assert(output.start() && playbackIndex == 4 && captureIndex == 0);
        assert(mic.select(Path::MainMic) && captureIndex == 1);
        assert(output.start() && mic.start());
        assert((writes == std::vector<std::string>{"HP_NO_MIC", "Main Mic", "HP_NO_MIC", "Main Mic"}));
        playbackIndex = 2;  // A different client acquired the output.
        assert(!output.start());
        assert(output.stop() && playbackIndex == 2);
        assert(!output.start() && playbackIndex == 2);
        playbackIndex = 0;
        assert(output.start() && playbackIndex == 4);
        playbackIndex = 0;
        stale = true;
        assert(!output.start() && playbackIndex == 0 && opened == 1);
        stale = false;
        assert(output.start() && playbackIndex == 4);
        captureIndex = -1;
        assert(!mic.start());
        captureIndex = 0;
        assert(mic.start() && captureIndex == 1);
        assert(output.stop() && mic.stop());
    }
    writes.clear();
    {
        Route mic, output;
        assert(mic.select(Path::MainMic) && mic.start());
        assert(output.select(Path::Speaker) && output.start());
        captureIndex = 2;  // A new client selected Hands Free Mic.
        playbackIndex = 4;
        assert(mic.stop() && captureIndex == 2);
        // Switching to the new owner's path must not first switch it off.
        assert(!output.select(Path::Headphones) && playbackIndex == 4);
    }
    assert(captureIndex == 2 && playbackIndex == 4 && !opened);
    assert((writes == std::vector<std::string>{"Main Mic", "SPK"}));
    captureIndex = playbackIndex = 0;
    writes.clear();
    {
        Route mic;
        assert(mic.select(Path::MainMic) && mic.start());
        captureIndex = 3;  // Destruction must preserve BT Sco Mic too.
    }
    assert(captureIndex == 3 && writes.size() == 1 && !opened);
    captureIndex = 0;
    {
        Route mic;
        assert(mic.select(Path::MainMic) && mic.start());
        failCaptureOff = true;
        assert(!mic.select(Path::Off));
        failCaptureOff = false;
        captureIndex = -1;  // A codec fault requires an explicit power-down retry.
        assert(mic.stop() && captureIndex == 0 && writes.back() == "MIC OFF");
    }
    {
        Route output;
        assert(output.select(Path::Speaker) && output.start());
        failPlaybackOff = true;
        assert(!output.select(Path::Headphones));
        failPlaybackOff = false;
        // The requested path is now Failed, but the speaker is still ours.
        assert(output.stop() && playbackIndex == 0 && writes.back() == "OFF");
    }
    assert(!opened);
}
