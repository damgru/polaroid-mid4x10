// Host-only tinyalsav2 substitute. No sound device is opened.
#include "Mid4x10Playback.h"

#include <cassert>
#include <string>
#include <vector>

using Route = aidl::android::hardware::audio::core::primary::Mid4x10Playback;
using Path = Route::Path;

struct mixer {} card;
struct mixer_ctl {} control;
static const char* cardName = "MID4X10";
static const char* labels[] = {"OFF", "RCV", "SPK", "HP", "HP_NO_MIC"};
static mixer_ctl_type type = MIXER_CTL_TYPE_ENUM;
static int indexNow = 0, opened = 0;
static bool missing = false, stale = false, failOff = false;
static std::vector<std::string> writes;

mixer* mixer_open(unsigned id) {
    assert(id == 0 && !opened);
    ++opened;
    return &card;
}
void mixer_close(mixer* m) {
    assert(m == &card && opened == 1);
    --opened;
}
const char* mixer_get_name(const mixer*) { return cardName; }
mixer_ctl* mixer_get_ctl_by_name(mixer*, const char* name) {
    assert(!std::strcmp(cardName, "MID4X10") && !std::strcmp(name, "Playback Path"));
    return missing ? nullptr : &control;
}
mixer_ctl_type mixer_ctl_get_type(const mixer_ctl*) { return type; }
unsigned mixer_ctl_get_num_values(const mixer_ctl*) { return 1; }
unsigned mixer_ctl_get_num_enums(const mixer_ctl*) { return 5; }
int mixer_ctl_get_value(const mixer_ctl*, unsigned id) {
    assert(id == 0);
    return indexNow;
}
const char* mixer_ctl_get_enum_string(mixer_ctl*, unsigned n) {
    assert(n < 5);
    return labels[n];
}
int mixer_ctl_set_enum_by_string(mixer_ctl* ctl, const char* name) {
    assert(ctl == &control && opened);
    writes.emplace_back(name);
    if (failOff && writes.back() == "OFF") return -1;
    for (int i = 0; i < 5; ++i) {
        if (writes.back() == labels[i]) {
            if (!stale) indexNow = i;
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
        missing = true;
        assert(!route.start() && route.stop());
        missing = false;
        type = MIXER_CTL_TYPE_INT;
        assert(!route.start() && route.stop());
        type = MIXER_CTL_TYPE_ENUM;
        for (int value : {-1, 4, 5}) {
            indexNow = value;
            assert(!route.start() && route.stop());
        }
        assert(writes.empty());
        indexNow = 0;
        stale = true;
        assert(!route.start() && !opened);
        assert((writes == std::vector<std::string>{"SPK", "OFF"}));
        stale = false;
        assert(route.start());
        failOff = true;
        assert(!route.select(Path::Headphones));
        assert(writes.back() == "OFF" && indexNow == 2);
        failOff = false;
        assert(route.select(Path::Headphones) && indexNow == 4);
        missing = true;
        assert(!route.select(Path::Speaker) && indexNow == 0);
        assert(!route.start() && !opened);
        missing = false;
        assert(route.select(Path::Headphones) && route.start() && indexNow == 4);
        assert(route.select(Path::Speaker) && indexNow == 2);
        missing = true;
        assert(!route.select(Path::Headphones));
        missing = false;
        assert(route.select(Path::Speaker) && indexNow == 2);
    }
    assert(!opened && indexNow == 0);
}
