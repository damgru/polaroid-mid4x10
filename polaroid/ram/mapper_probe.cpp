// QEMU client of minigbm's stable Android Mapper ABI.
#include <android/hardware/graphics/mapper/utils/IMapperMetadataTypes.h>
#include <hardware/gralloc.h>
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
