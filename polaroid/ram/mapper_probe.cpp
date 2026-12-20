// QEMU client of minigbm's stable Android Mapper ABI.
#include <android/hardware/graphics/mapper/utils/IMapperMetadataTypes.h>
#include <hardware/gralloc.h>
#include <gralloctypes/Gralloc4.h>
#include <sys/stat.h>
#include <stdio.h>
#include <unistd.h>

using namespace android::hardware::graphics::mapper;
using Type = aidl::android::hardware::graphics::common::StandardMetadataType;

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Mapper 5 failure: %s\n", #test); return -1; \
} } while (0)

template<Type T>
static auto read_metadata(const AIMapperV5& api, buffer_handle_t handle)
{
    alignas(8) unsigned char data[4096];
    using Codec = typename StandardMetadata<T>::value;
    int size = api.getStandardMetadata(handle, static_cast<int64_t>(T), data, sizeof(data));
    if (size <= 0 || static_cast<size_t>(size) > sizeof(data))
        return decltype(Codec::decode(data, 0)){};
    return Codec::decode(data, size);
}

extern "C" int check_mapper(buffer_handle_t handle, int width, int height, int stride,
                            uint32_t format, int count, const int *offsets, const int *strides)
{
    AIMapper *mapper = nullptr;
    CHECK(AIMapper_loadIMapper(&mapper) == AIMAPPER_ERROR_NONE);
    CHECK(mapper && mapper->version == AIMAPPER_VERSION_5);
    const auto& api = mapper->v5;
    buffer_handle_t imported = nullptr;
    CHECK(api.importBuffer(handle, &imported) == AIMAPPER_ERROR_NONE);
    CHECK(imported && imported != handle && imported->data[0] != handle->data[0]);
    uint32_t fds = 0, ints = 0;
    CHECK(api.getTransportSize(imported, &fds, &ints) == AIMAPPER_ERROR_NONE);
    CHECK(fds == handle->numFds && ints == handle->numInts);
    CHECK(read_metadata<Type::WIDTH>(api, imported) == width);
    CHECK(read_metadata<Type::HEIGHT>(api, imported) == height);
    CHECK(read_metadata<Type::STRIDE>(api, imported) == stride);
    CHECK(read_metadata<Type::PIXEL_FORMAT_FOURCC>(api, imported) == format);
    CHECK(read_metadata<Type::PIXEL_FORMAT_MODIFIER>(api, imported) == 0);
    auto planes = read_metadata<Type::PLANE_LAYOUTS>(api, imported);
    CHECK(planes && planes->size() == count);
    for (int i = 0; i < count; ++i) {
        const auto& plane = (*planes)[i];
        CHECK(plane.offsetInBytes == offsets[i] && plane.strideInBytes == strides[i]);
        CHECK(plane.totalSizeInBytes >= strides[i] * (i ? height / 2 : height));
    }
    void *pixels = nullptr;
    constexpr uint64_t read = GRALLOC_USAGE_SW_READ_OFTEN;
    CHECK(api.lock(imported, read, {0, 0, width + 1, height}, -1, &pixels) == AIMAPPER_ERROR_BAD_VALUE);
    CHECK(api.lock(imported, read, {0, 0, width, height}, -1, &pixels) == AIMAPPER_ERROR_NONE);
    CHECK(pixels);
    for (int row = 0; row < height; ++row) {
        const auto *line = static_cast<const uint8_t *>(pixels) + row * strides[0];
        for (int col = 0; col < width; ++col) {
            if (count == 1) {
                CHECK(reinterpret_cast<const uint32_t *>(line)[col] ==
                      (0xffff0000u ^ (row * width + col)));
            } else {
                CHECK(line[col] == (row & 255));
            }
        }
    }
    int fence = -1;
    CHECK(api.unlock(imported, &fence) == AIMAPPER_ERROR_NONE);
    if (fence >= 0)
        close(fence);
    CHECK(api.freeBuffer(imported) == AIMAPPER_ERROR_NONE);
    dprintf(1, "Mapper 5 verified %dx%d\n", width, height);
    return 0;
}

#ifdef YV12_TEST
// Check both VKMS layouts used by the ARM AVC probe. YV12 stores V before U,
// although Android's flexible YUV_420_888 Image presents U before V.
using Layout = aidl::android::hardware::graphics::common::PlaneLayout;
static bool yv12_layout(const std::vector<Layout>& planes, int height)
{
    using namespace android::gralloc4;
    if (planes.size() != 3 || (height != 240 && height != 192)) return false;
    const auto components = {PlaneLayoutComponentType_Y, PlaneLayoutComponentType_CR,
                             PlaneLayoutComponentType_CB};
    int offset = 0, index = 0;
    for (const auto& expected : components) {
        const auto& plane = planes[index];
        const int sub = index ? 2 : 1;
        const int pitch = 384 / sub, rows = height / sub;
        if (plane.components.size() != 1 || plane.components[0].type != expected ||
            plane.components[0].offsetInBits != 0 || plane.components[0].sizeInBits != 8 ||
            plane.sampleIncrementInBits != 8 || plane.horizontalSubsampling != sub ||
            plane.verticalSubsampling != sub || plane.widthInSamples != pitch ||
            plane.heightInSamples != rows || plane.strideInBytes != pitch ||
            plane.offsetInBytes != offset || plane.totalSizeInBytes != pitch * rows)
            return false;
        offset += pitch * rows;
        ++index;
    }
    return true;
}

extern "C" int check_yv12(buffer_handle_t handle, int height, int stride)
{
    CHECK(handle && handle->numFds == 4 && stride == 384 && (height == 240 || height == 192));
    struct stat base = {};
    CHECK(fstat(handle->data[0], &base) == 0 && base.st_size >= stride * height * 3 / 2);
    for (int i = 1; i < 4; ++i) {
        struct stat st = {};
        CHECK(fstat(handle->data[i], &st) == 0);
        CHECK((st.st_dev == base.st_dev && st.st_ino == base.st_ino) == (i < 3));
    }

    AIMapper *mapper = nullptr;
    CHECK(AIMapper_loadIMapper(&mapper) == AIMAPPER_ERROR_NONE);
    CHECK(mapper && mapper->version == AIMAPPER_VERSION_5);
    const auto& api = mapper->v5;
    buffer_handle_t imported = nullptr;
    CHECK(api.importBuffer(handle, &imported) == AIMAPPER_ERROR_NONE && imported);
    CHECK(read_metadata<Type::WIDTH>(api, imported) == 384);
    CHECK(read_metadata<Type::HEIGHT>(api, imported) == height);
    CHECK(read_metadata<Type::STRIDE>(api, imported) == stride);
    CHECK(read_metadata<Type::PIXEL_FORMAT_FOURCC>(api, imported) == HAL_PIXEL_FORMAT_YV12);
    CHECK(read_metadata<Type::PIXEL_FORMAT_MODIFIER>(api, imported) == 0);
    auto planes = read_metadata<Type::PLANE_LAYOUTS>(api, imported);
    CHECK(planes && yv12_layout(*planes, height));
    // Mutate local metadata only, never the imported native handle.
    auto bad = *planes;
    std::swap(bad[1].components, bad[2].components);
    CHECK(!yv12_layout(bad, height));
    bad = *planes;
    bad[2].offsetInBytes--;
    CHECK(!yv12_layout(bad, height));
    bad = *planes;
    bad[1].strideInBytes *= 2;
    CHECK(!yv12_layout(bad, height));

    for (bool write : {true, false}) {
        void *pixels = nullptr;
        const uint64_t usage = write ? GRALLOC_USAGE_SW_WRITE_OFTEN : GRALLOC_USAGE_SW_READ_OFTEN;
        CHECK(api.lock(imported, usage, {0, 0, 384, height}, -1, &pixels) == AIMAPPER_ERROR_NONE);
        CHECK(pixels);
        for (int i = 0; i < 3; ++i) {
            const auto& plane = (*planes)[i];
            auto *data = static_cast<uint8_t *>(pixels) + plane.offsetInBytes;
            for (int j = 0; j < plane.totalSizeInBytes; ++j) {
                const uint8_t expected = (j + i * 73) & 255;
                if (write) data[j] = expected;
                else CHECK(data[j] == expected);
            }
        }
        int fence = -1;
        CHECK(api.unlock(imported, &fence) == AIMAPPER_ERROR_NONE);
        CHECK(fence == -1); // The software VKMS mapper completes CPU access synchronously.
    }
    CHECK(api.freeBuffer(imported) == AIMAPPER_ERROR_NONE);
    return 0;
}
#endif
