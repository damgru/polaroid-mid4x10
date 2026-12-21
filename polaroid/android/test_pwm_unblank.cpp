// Exercise the Android controller against an in-memory panel with failing writes.
#include "utils/SysfsBacklightController.h"
#include <cstdlib>
#include <cstdio>
#include <vector>

using namespace android::drm_hwcomposer;

struct Panel final : BacklightFileInterface {
    std::string fail;
    std::vector<std::string> writes;

    bool ReadFileToString(const std::string& path, std::string* out) override {
        const auto key = path.substr(path.rfind('/') + 1);
        if (key == "bl_power") *out = "4";
        else if (key == "max_brightness") *out = "255";
        else if (key == "scale") *out = "linear";
        else return false;
        return true;
    }

    bool WriteStringToFile(const std::string& value, const std::string& path) override {
        const auto key = path.substr(path.rfind('/') + 1);
        writes.push_back(key + "=" + value);
        return fail != key;
    }
};

int main() {
    auto panel = std::make_unique<Panel>();
    auto* io = panel.get();
    auto controller = SysfsBacklightController::CreateInstanceFromName("backlight", std::move(panel));
    if (!controller) return 2;

    auto step = [&](std::optional<float> level, const std::string& fail,
                    const std::vector<std::string>& expected) {
        io->fail = fail;
        io->writes.clear();
        if (controller->SetBrightness(level) != fail.empty() || io->writes != expected) {
            std::fprintf(stderr, "Unexpected result or order:");
            for (const auto& write : io->writes) std::fprintf(stderr, " %s", write.c_str());
            std::fprintf(stderr, "\n");
            std::exit(1);
        }
    };
    step(0.25F, "", {"brightness=63", "bl_power=0"});
    step(0.75F, "", {"brightness=191"});
    // BrightnessSynchronizer maps Android levels 1..255 to 0..1.
    step((102.F - 1) / 254, "", {"brightness=101"});
    step((129.F - 1) / 254, "", {"brightness=128"});
    step({}, "bl_power", {"bl_power=4"});
    step({}, "", {"bl_power=4"});
    step({}, "", {});
    step(0.5F, "brightness", {"brightness=127"});
    step(0.5F, "bl_power", {"brightness=127", "bl_power=0"});
    step(0.5F, "", {"brightness=127", "bl_power=0"});
    std::puts("\nPASS brightness before unblank and retry after each failed write");
}
