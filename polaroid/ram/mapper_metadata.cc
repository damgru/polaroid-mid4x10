// QEMU only. Exercise the minigbm descriptor used by the AIDL allocator without Binder.
#include "cros_gralloc/cros_gralloc_driver.h"
#include "cros_gralloc/cros_gralloc_buffer_metadata.h"
#include <hardware/gralloc.h>
#include <android/hardware/graphics/mapper/utils/IMapperMetadataTypes.h>
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <cstring>
#include <cstdio>

using namespace android::hardware::graphics::mapper;
using Type = aidl::android::hardware::graphics::common::StandardMetadataType;
using Space = aidl::android::hardware::graphics::common::Dataspace;
#define MUST(expr)                                                 \
    do {                                                           \
        if (!(expr)) {                                             \
            dprintf(1, "META FAIL line %d %s\n", __LINE__, #expr); \
            return -1;                                             \
        }                                                          \
    } while (0)
static constexpr char name[] = "VKMS-probe-RGBA";

extern "C" int make_buffer(int w, int h, int usage, int format, buffer_handle_t* out, int* stride) {
    const bool camera = format != HAL_PIXEL_FORMAT_RGBA_8888;
    const unsigned planes = camera ? 2 : 1;
    auto driver = cros_gralloc_driver::get_instance();
    MUST(driver);
    cros_gralloc_buffer_descriptor d{};
    d.width = w;
    d.height = h;
    d.droid_format = format;
    d.droid_usage = usage;
    d.drm_format = cros_gralloc_convert_format(d.droid_format);
    d.use_flags = cros_gralloc_convert_usage(d.droid_usage);
    d.enable_metadata_fd = true;
    d.client_metadata_size = w > 1 ? 0 : 64;
    d.name = camera ? "VKMS-probe-NV12" : name;
    MUST(driver->is_supported(&d));
    native_handle_t* raw = nullptr;
    MUST(driver->allocate(&d, &raw) == 0 && raw && raw->numFds == int(planes + 1));
    auto hnd = cros_gralloc_convert_handle(raw);
    MUST(hnd && hnd->num_planes == planes);
    MUST(hnd->reserved_region_size ==
         sizeof(cros_gralloc_buffer_metadata) + d.client_metadata_size);
    *out = raw;
    *stride = hnd->pixel_stride;
    return 0;
}

extern "C" int make_handle(int w, int h, int usage, buffer_handle_t* out, int* stride) {
    return make_buffer(w, h, usage, HAL_PIXEL_FORMAT_RGBA_8888, out, stride);
}

template <Type T>
static auto get(const AIMapperV5& a, buffer_handle_t h) {
    alignas(8) unsigned char blob[4096];
    using Codec = typename StandardMetadata<T>::value;
    int n = a.getStandardMetadata(h, static_cast<int64_t>(T), blob, sizeof(blob));
    if (n <= 0 || size_t(n) > sizeof(blob)) return decltype(Codec::decode(blob, 0)){};
    return Codec::decode(blob, n);
}

extern "C" int check_metadata(const AIMapperV5* api, buffer_handle_t h, int w, int height,
                              int stride, bool heap) {
    auto hnd = cros_gralloc_convert_handle(h);
    MUST(hnd && hnd->numFds == 2 && hnd->fds[0] != hnd->fds[1]);
    struct stat st{};
    MUST(!fstat(hnd->fds[1], &st));
    if (heap) {
        dma_buf_export_sync_file sync{DMA_BUF_SYNC_READ, -1};
        MUST(!ioctl(hnd->fds[1], DMA_BUF_IOCTL_EXPORT_SYNC_FILE, &sync) && sync.fd >= 0);
        close(sync.fd);
    } else {
        MUST(fcntl(hnd->fds[1], F_GET_SEALS) >= 0);
    }
    MUST(st.st_size >= 0 && uint64_t(st.st_size) >= hnd->reserved_region_size);
    const auto& a = *api;
    MUST(get<Type::NAME>(a, h) == name);
    MUST(get<Type::WIDTH>(a, h) == w && get<Type::HEIGHT>(a, h) == height);
    MUST(get<Type::STRIDE>(a, h) == stride && get<Type::PIXEL_FORMAT_MODIFIER>(a, h) == 0);
    MUST(get<Type::DATASPACE>(a, h) == Space::UNKNOWN);
    alignas(8) unsigned char encoded[256];
    using Codec = typename StandardMetadata<Type::DATASPACE>::value;
    int n = Codec::encode(Space::SRGB, encoded, sizeof(encoded));
    MUST(n > 0 && size_t(n) <= sizeof(encoded));
    MUST(!a.setStandardMetadata(h, static_cast<int64_t>(Type::DATASPACE), encoded, n));
    MUST(get<Type::DATASPACE>(a, h) == Space::SRGB);
    void* region = nullptr;
    uint64_t size = UINT64_MAX;
    auto err = a.getReservedRegion(h, &region, &size);
    const bool regionOk = !err && size == (w > 1 ? 0U : 64U) && (size == 0 || region);
    if (regionOk && size) memset(region, 0xa5, size);
    dprintf(1, "META %s %dx%d fields verified SRGB reserved=%s\n", heap ? "heap" : "memfd", w,
            height, regionOk ? "verified" : "failed");
    return regionOk ? 1 : 0;
}

extern "C" int confirm_metadata(buffer_handle_t handle, int w, bool regionOk) {
    auto driver = cros_gralloc_driver::get_instance();
    auto h = cros_gralloc_convert_handle(handle);
    MUST(h && driver);
    bool ok = false;
    driver->with_buffer(h, [&](cros_gralloc_buffer* b) {
        std::optional<Space> s;
        void* base = nullptr;
        uint64_t size = 0;
        ok = !b->get_dataspace(&s) && s == Space::SRGB &&
             !b->get_client_reserved_region(&base, &size) && size == (w > 1 ? 0U : 64U);
        if (ok && regionOk)
            for (uint64_t i = 0; i < size; ++i) ok &= static_cast<uint8_t*>(base)[i] == 0xa5;
    });
    MUST(ok);
    return 0;
}
