"""Exercise the API 22 client's validation and cleanup without Binder or hardware."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from android import build_stock_omx as omx

# Only the host test uses these stand-ins. The target uses NDK API 22 headers and stubs.
FAKE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
typedef int AMediaCodec, AMediaFormat;
typedef struct { int32_t offset, size; int64_t presentationTimeUs; uint32_t flags; } AMediaCodecBufferInfo;
enum { AMEDIACODEC_INFO_TRY_AGAIN_LATER = -1, AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED = -2,
       AMEDIACODEC_INFO_OUTPUT_BUFFERS_CHANGED = -3, AMEDIACODEC_BUFFER_FLAG_CODEC_CONFIG = 2,
       AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM = 4 };
enum mode { OK, PADDED, CONFIG, SHORT_INPUT, BAD_PTS, BAD_PIXEL, OPAQUE, SHORT_OUTPUT,
            NO_EOS, EARLY_EOS, EXTRA, STOP, STALL, EOS_WITH_DATA };
static enum mode mode;
static int sent, received, tick, opened, running, formats, held, csd;
static uint8_t fake_input[4096], image[352 * 192];
static int fake_clock(int id, struct timespec *now) {
    assert(id == CLOCK_MONOTONIC);
    now->tv_sec = tick++;
    return 0;
}
#define clock_gettime fake_clock
static AMediaCodec *AMediaCodec_createCodecByName(const char *name) {
    assert(!strcmp(name, "OMX.rk.video_decoder.avc") && !opened);
    opened = 1;
    return &opened;
}
static AMediaFormat *AMediaFormat_new(void) { ++formats; return &formats; }
#define AMediaFormat_setString(f,k,v) assert(!strcmp(k,"mime") && !strcmp(v,"video/avc"))
#define AMediaFormat_setInt32(f,k,v) assert((v)==320 || (v)==192)
#define AMediaFormat_setBuffer(f,k,v,s) do { assert((s)>4 && ((v)[4]&31)==7+csd); ++csd; } while(0)
#define AMediaFormat_delete(f) (--formats)
#define AMediaCodec_configure(c,f,s,d,x) (mode==CONFIG)
#define AMediaCodec_start(c) (running=1,0)
#define AMediaCodec_stop(c) (running=0,mode==STOP)
#define AMediaCodec_delete(c) (opened=0,0)
#define AMediaCodec_dequeueInputBuffer(c,t) (mode==STALL ? -1 : 0)
#define AMediaCodec_getInputBuffer(c,i,n) (*(n)=mode==SHORT_INPUT ? 0 : sizeof(fake_input),fake_input)
static int AMediaCodec_queueInputBuffer(AMediaCodec *c, size_t i, int off, size_t n,
                                        int64_t pts, int flags) {
    assert(*c && running && !i && !off && pts==1000000+sent*100000 && csd==2);
    if (sent==4)
        assert(flags==4 && !n);
    else
        assert(!flags && n>4 && (fake_input[4]&31)==(sent ? 1 : 5));
    ++sent;
    return 0;
}
static int AMediaCodec_dequeueOutputBuffer(AMediaCodec *c, AMediaCodecBufferInfo *info, int timeout) {
    assert(*c && timeout>0 && !held);
    if (mode==STALL || (mode==NO_EOS && received==4))
        return -1;
    if (tick==2)
        return -2;
    if (mode==EOS_WITH_DATA && received==3 && sent<5)
        return -1;
    held = 1;
    bool data = received<4 || mode==EXTRA;
    info->size = !data ? 0 : (mode==SHORT_OUTPUT ? 319*192 : 320*192*3/2);
    info->presentationTimeUs = 1000000+received*100000+(mode==BAD_PTS);
    info->offset = 1234;  // legacy NDK does not promise a valid offset
    info->flags = (!data || mode==EARLY_EOS || (mode==EOS_WITH_DATA && received==3)) ? 4 : 0;
    int stride = mode==PADDED ? 352 : 320;
    for (int row=0; row<192; row++)
        for (int x=0; x<320; x++)
            image[row*stride+x] = 32 + 48*((received+row/96*2+x/160)%4);
    if (mode==BAD_PIXEL)
        image[319+191*stride] ^= 1;
    ++received;
    return 0;
}
#define AMediaCodec_getOutputFormat(c) AMediaFormat_new()
static bool AMediaFormat_getInt32(AMediaFormat *f, const char *key, int32_t *v) {
    assert(*f);
    if (!strcmp(key,"width")) *v=320;
    else if (!strcmp(key,"height")) *v=192;
    else if (!strcmp(key,"stride")) {
        if (mode==OK) return false;
        *v=mode==PADDED ? 352 : 320;
    } else if (!strcmp(key,"color-format")) *v=mode==OPAQUE ? 99 : mode==PADDED ? 21 : 19;
    else return false;
    return true;
}
#define AMediaCodec_getOutputBuffer(c,i,n) (*(n)=0,image)
#define AMediaCodec_releaseOutputBuffer(c,i,r) (assert(held && !(r)),held=0,0)
"""

MAIN = r"""
#include "stock_omx.c"
int main(void) {
    const int expected[] = {0,0,4,12,21,25,23,23,11,18,21,6,11,0};
    for (mode=OK; mode<=EOS_WITH_DATA; ++mode) {
        sent=received=tick=csd=0;
        int result = decode();
        if (result != expected[mode]) {
            fprintf(stderr, "mode=%d got=%d expected=%d\n", mode, result, expected[mode]);
            return 1;
        }
        assert(!opened && !running && !formats && !held);
    }
}
"""


class StockOmxTest(unittest.TestCase):
    def test_private_output_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "alias").symlink_to(root / "src")
            for dest in (root / "alias/test", root / "out/test", omx.SOURCE.parent):
                with self.assertRaises(ValueError):
                    omx.build(root / "src", root / "out", dest)
            with self.assertRaises(FileExistsError):
                omx.build(root / "src", root / "out", root)

    @unittest.skipUnless(shutil.which("cc") and shutil.which("ffmpeg"), "requires cc and ffmpeg")
    def test_decode_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "media").mkdir()
            (root / "media/NdkMediaCodec.h").write_text(FAKE)
            (root / "media/NdkMediaFormat.h").touch()
            (root / "stock_omx_frames.h").write_text(omx.header(omx.fixture()))
            subprocess.run(["cc", "-DHOST_TEST", "-I", root, "-I", omx.SOURCE.parent,
                            "-x", "c", "-", "-o", root / "test"], input=MAIN, text=True, check=True)
            subprocess.run([root / "test"], cwd=root, check=True, timeout=5, stdout=subprocess.PIPE)

    @unittest.skipUnless(os.getenv("AVC_AOSP") and os.getenv("AVC_OUT"), "requires AOSP NDK stubs")
    def test_binder_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = omx.build(Path(os.environ["AVC_AOSP"]), Path(os.environ["AVC_OUT"]),
                               Path(tmp) / "probe", pool=True)
            elf = subprocess.check_output(["readelf", "-W", "-ds", binary], text=True)
            for name in ("libbinder.so", "libutils.so", "libmediandk.so", "libc.so"):
                self.assertIn(f"[{name}]", elf)
            self.assertEqual(elf.count("(NEEDED)"), 4)
            # Platform ABI is specific to the checked stock build.
            imports = {line.split()[7].split("@")[0] for line in elf.splitlines()
                       if " UND " in line and "_Z" in line}
            self.assertEqual(imports, {"_ZN7android12ProcessState4selfEv",
                                       "_ZN7android12ProcessState15startThreadPoolEv",
                                       "_ZNK7android7RefBase9decStrongEPKv"})

    @unittest.skipUnless(os.getenv("AVC_AOSP") and os.getenv("AVC_OUT"), "requires AOSP NDK stubs")
    def test_api22(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "probe"
            binary = omx.build(Path(os.environ["AVC_AOSP"]), Path(os.environ["AVC_OUT"]), dest)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o700)
            elf = subprocess.check_output(["readelf", "-W", "-lhd", binary], text=True)
            for value in ("ELF32", "ARM", "/system/bin/linker", "PIE", "[libmediandk.so]", "[libc.so]"):
                self.assertIn(value, elf)
            self.assertEqual(elf.count("(NEEDED)"), 2)


if __name__ == "__main__":
    unittest.main()
