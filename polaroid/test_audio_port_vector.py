"""Compare the original and patched AOSP port enumeration on a host C++ runtime."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path("services/audiopolicy/managerdefault/AudioPolicyManager.cpp")
PATCH = Path(__file__).resolve().parent / "android/mid4x10-audio-port-vector.patch"


def enumeration(source):
    start = source.index("status_t AudioPolicyManager::listAudioPorts(")
    return source[start:source.index("\n}", start) + 2]


HARNESS = r"""
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <new>
#include <vector>

// The device and mix mocks allocate nothing while listing ports.
static size_t allocations;
void* operator new(size_t size) {
    ++allocations;
    if (void* p = std::malloc(size)) return p;
    throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }

#define ALOGVV(...) ((void)0)
using status_t = int;
constexpr int NO_ERROR = 0, BAD_VALUE = -22;
enum audio_port_role_t { AUDIO_PORT_ROLE_NONE, AUDIO_PORT_ROLE_SOURCE, AUDIO_PORT_ROLE_SINK };
enum audio_port_type_t { AUDIO_PORT_TYPE_NONE, AUDIO_PORT_TYPE_DEVICE, AUDIO_PORT_TYPE_MIX,
                         AUDIO_PORT_TYPE_SESSION };
constexpr int AUDIO_DEVICE_IN_STUB = 17, AUDIO_DEVICE_OUT_STUB = 18;

struct audio_port_v7 {
    int id, flags;
    bool operator==(const audio_port_v7&) const = default;
};

struct Endpoint {
    int id, kind = 0;
    bool duplicate = false;
    int type() const { return kind; }
    bool isDuplicated() const { return duplicate; }
    void toAudioPort(audio_port_v7* p) const {
        p->id = id;
        // Device conversions rely on value initialization. Mixes fill both fields.
        if (id >= 30) p->flags = id + 1;
    }
};

struct AudioPolicyManager {
    std::vector<const Endpoint*> mAvailableOutputDevices, mAvailableInputDevices, mInputs, mOutputs;
    unsigned generation = 0;
    unsigned curAudioPortGeneration() const { return generation; }
    status_t listAudioPorts(audio_port_role_t, audio_port_type_t, std::vector<audio_port_v7>&, unsigned*);
    status_t patched(audio_port_role_t, audio_port_type_t, std::vector<audio_port_v7>&, unsigned*);
};

#include "original.inc"
#include "patched.inc"

int main() {
    AudioPolicyManager m;
    const Endpoint speaker{10}, headset{11}, outStub{12, AUDIO_DEVICE_OUT_STUB};
    const Endpoint mic{20}, inStub{21, AUDIO_DEVICE_IN_STUB};
    const Endpoint input{30}, output{40}, duplicate{41, 0, true};
    std::vector<audio_port_v7> before, after;
    for (bool populated : {true, false}) {
        if (populated) {
            m.mAvailableOutputDevices = {&speaker, &outStub, &headset};
            m.mAvailableInputDevices = {&inStub, &mic};
            m.mInputs = {&input};
            m.mOutputs = {&duplicate, &output};
        } else {
            m = {};
        }
        for (auto role : {AUDIO_PORT_ROLE_NONE, AUDIO_PORT_ROLE_SOURCE, AUDIO_PORT_ROLE_SINK}) {
            for (auto type : {AUDIO_PORT_TYPE_NONE, AUDIO_PORT_TYPE_DEVICE, AUDIO_PORT_TYPE_MIX,
                              AUDIO_PORT_TYPE_SESSION}) {
                for (int repeat = 0; repeat < 2; ++repeat) {
                    unsigned a = 0, b = 0;
                    ++m.generation;
                    allocations = 0;
                    assert(m.listAudioPorts(role, type, before, &a) == NO_ERROR);
                    const auto baseline = allocations;
                    allocations = 0;
                    assert(m.patched(role, type, after, &b) == NO_ERROR);
                    const auto candidate = allocations;
                    assert(a == m.generation && b == a && before == after);
                    if (repeat) assert(candidate == 0);
                    if (populated && role == AUDIO_PORT_ROLE_NONE && type == AUDIO_PORT_TYPE_NONE) {
                        assert((after == std::vector<audio_port_v7>{{10,0},{11,0},{20,0},{30,31},{40,41}}));
                        if (!repeat) {
                            std::printf("Five ports, host allocations %zu -> %zu\n", baseline, candidate);
                            assert(baseline > candidate && candidate == 1);
                        }
                    }
                    if (!populated || type == AUDIO_PORT_TYPE_SESSION) assert(after.empty());
                    const auto saved = before;
                    assert(m.listAudioPorts(role, type, before, nullptr) == BAD_VALUE);
                    assert(m.patched(role, type, after, nullptr) == BAD_VALUE);
                    assert(before == saved && after == saved);
                }
            }
        }
    }
}
"""


class PortVectorTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("AOSP"), "requires an unpatched Android 17 frameworks/av tree")
    def test_list_audio_ports(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = root / SOURCE
            source.parent.mkdir(parents=True)
            shutil.copyfile(Path(os.environ["AOSP"]) / "frameworks/av" / SOURCE, source)
            original = enumeration(source.read_text())
            subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-i", PATCH],
                           cwd=root, check=True)
            patched = enumeration(source.read_text())
            self.assertNotEqual(original, patched)
            (root / "original.inc").write_text(original)
            (root / "patched.inc").write_text(patched.replace("::listAudioPorts(", "::patched(", 1))
            (root / "test.cpp").write_text(HARNESS)
            subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "test.cpp", "-o", "test"],
                           cwd=root, check=True)
            subprocess.run([root / "test"], cwd=root, check=True)
