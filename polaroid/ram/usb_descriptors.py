"""Compile the local Android 17 FunctionFS descriptors into the ARM probe."""
import re
import subprocess


def between(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


def compile_descriptors(aosp, cxx, tmp):
    adb = aosp / "packages/modules/adb"
    mtp = aosp / "frameworks/av/media/mtp"
    constants = re.findall(r"^#define ADB_(?:CLASS|SUBCLASS|PROTOCOL) 0x[0-9a-fA-F]+$",
                           (adb / "adb.h").read_text(), re.M)
    if len(constants) != 3:
        raise ValueError("Unexpected ADB interface constants")
    daemon = (adb / "daemon/usb_ffs.cpp").read_text()
    media = (mtp / "MtpDescriptors.cpp").read_text()
    # Keep C++ initializers, including the OS descriptors and packing. No daemon,
    # transport or framework code is linked into this standalone test.
    src = tmp / "descriptors.cpp"
    src.write_text("""
#include <stdint.h>
#include <unistd.h>
#include "MtpDescriptors.h"
""" + between(media, "namespace android {", "bool writeDescriptors(") + """
}
""" + "\n".join(constants) + "\n" +
                   between(daemon, "#define MAX_PACKET_SIZE_FS", "bool open_functionfs(") + """
extern "C" int descriptors(int fd, int function) {
    if (function) {
        const auto& d = function == 1 ? android::mtp_desc_v2 : android::ptp_desc_v2;
        const auto& s = android::mtp_strings;
        return write(fd, &d, sizeof(d)) == sizeof(d) && write(fd, &s, sizeof(s)) == sizeof(s);
    }
""" + between(daemon, "struct desc_v2 v2_descriptor =", "if (out_control->get()") + """
    return write(fd, &v2_descriptor, sizeof(v2_descriptor)) == sizeof(v2_descriptor) &&
           write(fd, &strings, sizeof(strings)) == sizeof(strings);
}
""")
    obj = tmp / "descriptors.o"
    subprocess.run([*cxx, "-I", mtp, "-c", src, "-o", obj], check=True)
    return obj
