// Host harness. Mock fence export and CPU sync for a single test descriptor.
#include <cstdint>
#include <cstdio>
#include <cassert>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/ioctl.h>
#include <linux/dma-buf.h>
#include <drm/drm_fourcc.h>
#include <unistd.h>
#include <fcntl.h>
#include <cerrno>

constexpr uint64_t BO_USE_PROTECTED=256, GRALLOC_USAGE_PROTECTED=16384;
constexpr int HAL_PIXEL_FORMAT_BLOB=33, HAL_PIXEL_FORMAT_YV12=0x32315659;
constexpr uint32_t DRM_FORMAT_YVU420_ANDROID=fourcc_code('9','9','9','7');
constexpr uint64_t BO_USE_SW_READ_OFTEN=1<<9, BO_USE_SW_WRITE_OFTEN=1<<11;
constexpr uint64_t GRALLOC_USAGE_SW_READ_OFTEN=3, GRALLOC_USAGE_SW_WRITE_OFTEN=0x30;
constexpr uint64_t GRALLOC_USAGE_HW_TEXTURE=0x100, GRALLOC_USAGE_HW_COMPOSER=0x800;
constexpr uint64_t BO_USE_TEXTURE=1<<5, BO_USE_SCANOUT=1;
constexpr uint64_t GRALLOC_USAGE_HW_CAMERA_WRITE=0x20000, BO_USE_CAMERA_WRITE=1<<6;
constexpr int HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED=34, HAL_PIXEL_FORMAT_YCbCr_420_888=35;
constexpr uint32_t DRM_FORMAT_FLEX_IMPLEMENTATION_DEFINED=fourcc_code('9','9','9','8');
constexpr uint32_t DRM_FORMAT_FLEX_YCbCr_420_888=fourcc_code('9','9','9','9');
static uint32_t cros_gralloc_convert_format(int n) {
    switch (n) {
        case 1:return DRM_FORMAT_ABGR8888;
        case 2:return DRM_FORMAT_XBGR8888;
        case 3:return DRM_FORMAT_BGR888;
        case 4:return DRM_FORMAT_RGB565;
        case 5:return DRM_FORMAT_ARGB8888;
        case HAL_PIXEL_FORMAT_YV12:return DRM_FORMAT_YVU420_ANDROID;
        case 33:return DRM_FORMAT_R8;
        case HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED:return DRM_FORMAT_FLEX_IMPLEMENTATION_DEFINED;
        case HAL_PIXEL_FORMAT_YCbCr_420_888:return DRM_FORMAT_FLEX_YCbCr_420_888;
        default:return 0;
    }
}
struct cros_gralloc_buffer_metadata { char data[256]; };
struct Handle {
    int numFds=1, fds[4]={-1,-1,-1,-1};
    uint32_t num_planes=1, width=1024, height=600, format=DRM_FORMAT_ABGR8888,
        tiling=0, offsets[3]={0}, strides[3]={4096}, sizes[3]={4096*600}, pixel_stride=1024, id=1;
    int32_t droid_format=1;
    uint64_t format_modifier=0, usage=0x933, use_flags=0, total_size=4096*640, reserved_region_size=0;
};
using cros_gralloc_handle_t=const Handle *;
struct rectangle { uint32_t x, y, width, height; };
constexpr unsigned BO_MAP_READ=1, BO_MAP_WRITE=2, BO_MAP_READ_WRITE=3, DRV_MAX_PLANES=4;
struct cros_gralloc_buffer {
    Handle h;
    unsigned depth=0;
    int lock(const rectangle *, uint32_t, uint8_t **out) {
        ++depth;
        *out=reinterpret_cast<uint8_t *>(this);
        return 0;
    }
    int unlock() { assert(depth); --depth; return 0; }
    int get_plane_fd(int) {return h.fds[0];}
    uint32_t get_width(){return h.width;}
    uint32_t get_height(){return h.height;}
    uint32_t get_plane_stride(int){return h.strides[0];}
    uint32_t get_format(){return h.format;}
    int32_t get_android_format(){return h.droid_format;}
    uint64_t get_android_usage(){return h.usage;}
    uint64_t get_total_size(){return h.total_size;}
};
static int fake_dma=-1, alias1=-1, alias2=-1, foreign=-1;
static int last_fence = -1;
static int export_for_test(int fd, unsigned long op, dma_buf_export_sync_file *snapshot) {
    assert(op == DMA_BUF_IOCTL_EXPORT_SYNC_FILE && snapshot->flags == DMA_BUF_SYNC_READ);
    if (fd != fake_dma && fd != alias1 && fd != alias2 && fd != foreign) return ioctl(fd, op, snapshot);
    last_fence = snapshot->fd = dup(fd);
    return last_fence < 0 ? -1 : 0;
}
#ifdef MID4X10_VM_CAMERA_DUMB
// Record the minigbm allocation path without opening a DRM device.
constexpr uint64_t BO_QUIRK_DUMB32BPP=1;
struct bo { uint64_t quirks=0; };
static int drv_dumb_bo_create(bo *, uint32_t, uint32_t, uint32_t, uint64_t) {
    return 0;
}
static int drv_dumb_bo_create_ex(bo *buffer, uint32_t w, uint32_t h, uint32_t format,
                                 uint64_t flags, uint64_t quirks) {
    assert(w==524288 && h==1 && format==DRM_FORMAT_R8);
    assert(flags==(BO_USE_CAMERA_WRITE | BO_USE_SW_READ_OFTEN | BO_USE_SW_WRITE_OFTEN));
    buffer->quirks=quirks;
    return 0;
}
struct backend { decltype(&drv_dumb_bo_create) bo_create; };
struct driver { const struct backend *backend; };
#endif
#define ioctl export_for_test
#include "vm_import.h"
#undef ioctl

#include <cstring>
#include <vector>
static std::vector<uint64_t> events;
static int injected=0;
static int stub_ioctl(int fd, unsigned long op, dma_buf_sync *sync) {
    assert(op==DMA_BUF_IOCTL_SYNC && fd==fake_dma);
    if (injected) {errno=injected; injected=0; return -1;}
    events.push_back(sync->flags);
    return 0;
}
#define ioctl stub_ioctl
#define ALOGE(msg) fprintf(stderr, "%s", msg)
#include "vm_sync.h"
#undef ioctl
static void sync_test(cros_gralloc_buffer &b) {
    uint8_t *addr[4]={};
    rectangle all{}, region{3,4,1021,596};
    rectangle bad{UINT32_MAX,3,2,1}, wrap{1,1,UINT32_MAX,1}, empty{2,2,0,1};
    assert(vm_rect(&all,1024,600) && vm_rect(&region,1024,600));
    assert(!vm_rect(&bad,1024,600) && !vm_rect(&wrap,1024,600) && !vm_rect(&empty,1024,600));
    assert(vm_lock(&b,&bad,1,addr)==-EINVAL && vm_lock(&b,&all,0,addr)==-EINVAL);
    assert(vm_lock(&b,&region,8,addr)==-EINVAL);
    injected=EINTR;
    assert(!vm_lock(&b,&region,BO_MAP_READ,addr));
    assert(!vm_lock(&b,&all,BO_MAP_READ,addr));
    assert(vm_lock(&b,&all,BO_MAP_WRITE,addr)==-EBUSY);
    assert(vm_refresh(&b)==-EINVAL);
    assert(!vm_unlock(&b) && events.size()==1);
    injected=EAGAIN;
    assert(!vm_unlock(&b));
    assert((events==std::vector<uint64_t>{1,5}) && !b.depth);
    assert(vm_unlock(&b)==-EINVAL);
    events.clear();
    injected=EIO;
    assert(vm_lock(&b,&all,BO_MAP_WRITE,addr)==-EIO);
    assert(!addr[0] && vm_access.empty() && !b.depth);
    assert(!vm_lock(&b,&all,BO_MAP_WRITE,addr));
    assert(!vm_refresh(&b));
    injected=EACCES;
    assert(vm_unlock(&b)==-EACCES && b.depth==1);
    assert(!vm_unlock(&b) && vm_access.empty());
    assert((events==std::vector<uint64_t>{2,6,2,6}));
    events.clear();
    assert(!vm_lock(&b,&all,BO_MAP_READ_WRITE,addr));
    vm_finish(&b);
    assert((events==std::vector<uint64_t>{3,7}) && vm_access.empty());
    assert(vm_alloc_ok(1024,600,DRM_FORMAT_ABGR8888,0));
    assert(vm_alloc_ok(1,1,DRM_FORMAT_ABGR8888,0));
    assert(!vm_alloc_ok(UINT32_MAX,1,DRM_FORMAT_ABGR8888,0));
    assert(!vm_alloc_ok(1,UINT32_MAX,DRM_FORMAT_ABGR8888,0));
    assert(!vm_alloc_ok(0,600,DRM_FORMAT_ABGR8888,0));
    assert(!vm_alloc_ok(1,1,DRM_FORMAT_ABGR8888,UINT64_MAX));
    assert(!vm_alloc_ok(8192,8192,DRM_FORMAT_ABGR8888,0));
    assert(!vm_alloc_ok(64,64,DRM_FORMAT_NV12,0));
    puts("Host checks passed: bounds, nested reads, exclusion, START/END, refresh, EINTR/EAGAIN, failures, cleanup.");
}
static void yv12_test(uint64_t usage, uint64_t flags) {
    constexpr uint32_t format=DRM_FORMAT_YVU420_ANDROID;
    assert(vm_alloc_ok(384,240,format,0,usage,flags));
    assert(vm_yuv_bytes(384,240,usage,flags,false)==384*384);
    assert(vm_yuv_bytes(386,242,usage,flags,false)==448*384);
    assert(!vm_alloc_ok(384,241,format,0,usage,flags));
    assert(!vm_alloc_ok(383,240,format,0,usage,flags));
    assert(!vm_alloc_ok(384,240,format,0,0x133,flags));
    assert(!vm_alloc_ok(384,240,format,UINT64_MAX,usage,flags));
    assert(!vm_alloc_ok(UINT32_MAX-1,240,format,0,usage,flags));
    assert(!vm_alloc_ok(16384,16384,format,0,usage,flags));
    assert(vm_alloc_ok(386,242,format,64,usage,flags));
    assert(!vm_alloc_ok(384,240,format,0,0x833,flags));
    assert(!vm_alloc_ok(384,240,format,0,usage | GRALLOC_USAGE_PROTECTED,flags));
    assert(!vm_alloc_ok(384,240,format,0,usage,flags | BO_USE_PROTECTED));
    assert(!vm_alloc_ok(384,240,format,0,usage,flags | BO_USE_SCANOUT));
    assert(!vm_alloc_ok(384,240,format,0,usage,flags ^ BO_USE_TEXTURE));
    assert(!vm_alloc_ok(384,240,format,0,usage,flags ^ BO_USE_SW_READ_OFTEN));
    assert(!vm_alloc_ok(384,240,format,0,usage,flags ^ BO_USE_SW_WRITE_OFTEN));
    assert(!vm_alloc_ok(384,240,format,0,usage | (1ULL<<48),flags));
    Handle h;
    h.format=format; h.droid_format=HAL_PIXEL_FORMAT_YV12; h.usage=usage;
    h.use_flags=flags;
    h.numFds=h.num_planes=3;
    h.width=h.pixel_stride=h.strides[0]=384; h.height=240;
    h.strides[1]=h.strides[2]=192;
    h.offsets[1]=h.sizes[0]=384*240; h.sizes[1]=h.sizes[2]=192*120;
    h.offsets[2]=h.offsets[1]+h.sizes[1]; h.total_size=384*384;
    h.fds[0]=fake_dma=memfd_create("yv12",MFD_CLOEXEC);
    foreign=memfd_create("foreign",MFD_CLOEXEC);
    assert(fake_dma>=0 && foreign>=0);
    assert(!ftruncate(fake_dma,h.total_size) && !ftruncate(foreign,h.total_size));
    h.fds[1]=alias1=dup(fake_dma); h.fds[2]=alias2=dup(fake_dma);
    assert(alias1>=0 && alias2>=0 && vm_valid(&h));
    assert(vm_fd_size(foreign,h.total_size,false));
    h.fds[3]=memfd_create("meta",MFD_CLOEXEC);
    assert(h.fds[3]>=0 && !ftruncate(h.fds[3],256));
    h.reserved_region_size=256; h.total_size+=256; h.numFds=4;
    assert(vm_valid(&h));
#define BAD(change) do { Handle a=h; a.change; assert(!vm_valid(&a)); } while (0)
    BAD(numFds=3); BAD(numFds=5); BAD(num_planes=1); BAD(num_planes=UINT32_MAX);
    BAD(width=383); BAD(height=241); BAD(pixel_stride++); BAD(droid_format=1);
    BAD(usage=0x833); BAD(usage|=GRALLOC_USAGE_PROTECTED); BAD(usage|=1ULL<<48);
    BAD(use_flags|=BO_USE_SCANOUT); BAD(use_flags^=BO_USE_TEXTURE);
    BAD(use_flags^=BO_USE_SW_READ_OFTEN); BAD(use_flags^=BO_USE_SW_WRITE_OFTEN);
    BAD(usage=0x133); BAD(use_flags|=BO_USE_PROTECTED); BAD(use_flags=0);
    BAD(offsets[0]=1); BAD(offsets[1]++); BAD(offsets[2]--);
    BAD(strides[0]++); BAD(strides[1]--); BAD(strides[2]=0);
    BAD(sizes[0]++); BAD(sizes[1]--); BAD(sizes[2]=UINT32_MAX);
    BAD(total_size--); BAD(reserved_region_size=UINT64_MAX);
    BAD(fds[0]=foreign); BAD(fds[1]=foreign); BAD(fds[2]=foreign);
    BAD(fds[3]=fake_dma); BAD(fds[2]=-1); BAD(fds[3]=-1);
#undef BAD
    assert(!ftruncate(fake_dma,384*360) && !vm_valid(&h));
    for (int fd : h.fds) close(fd);
    close(foreign);
    fake_dma=alias1=alias2=foreign=-1;
    printf("YV12 usage=0x%llx: Y/V/U aliases, optional metadata and malformed imports passed.\n",
           (unsigned long long)usage);
}
static void nv12_test() {
    constexpr uint64_t usage=GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_SW_READ_OFTEN |
                             GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_HW_TEXTURE;
    constexpr uint64_t flags=BO_USE_CAMERA_WRITE | BO_USE_SW_READ_OFTEN |
                             BO_USE_SW_WRITE_OFTEN | BO_USE_TEXTURE;
    constexpr uint32_t y=640*480, bytes=640*768, meta=sizeof(cros_gralloc_buffer_metadata);
    constexpr uint64_t extra=(256ULL<<20)-bytes-meta;
#if defined(MID4X10_ROCKCHIP_GRALLOC) && !defined(MID4X10_VM_CAMERA_DUMB) && !defined(MID4X10_TEST_ROCKCHIP_VKMS)
    assert(!vm_alloc_ok(640,480,DRM_FORMAT_NV12,0,usage,flags));
    return;
#endif
    assert(vm_alloc_ok(640,480,DRM_FORMAT_NV12,0,usage,flags));
    assert(vm_alloc_ok(640,480,DRM_FORMAT_NV12,extra,usage,flags));
    assert(!vm_alloc_ok(640,480,DRM_FORMAT_NV12,extra+1,usage,flags));
    assert(!vm_alloc_ok(640,480,DRM_FORMAT_NV12,UINT64_MAX,usage,flags));
    assert(!vm_alloc_ok(639,480,DRM_FORMAT_NV12,0,usage,flags));
    assert(!vm_alloc_ok(640,481,DRM_FORMAT_NV12,0,usage,flags));
    assert(!vm_alloc_ok(0,480,DRM_FORMAT_NV12,0,usage,flags));
    assert(!vm_alloc_ok(640,UINT32_MAX-1,DRM_FORMAT_NV12,0,usage,flags));
    assert(!vm_alloc_ok(16384,16384,DRM_FORMAT_NV12,0,usage,flags));
    assert(!vm_alloc_ok(640,480,DRM_FORMAT_NV21,0,usage,flags));

    Handle h;
    h.format=DRM_FORMAT_NV12; h.droid_format=HAL_PIXEL_FORMAT_YCbCr_420_888;
    h.usage=usage; h.use_flags=flags;
    h.width=h.pixel_stride=h.strides[0]=h.strides[1]=640; h.height=480;
    h.offsets[1]=h.sizes[0]=y; h.sizes[1]=y/2; h.total_size=bytes;
    h.numFds=h.num_planes=2;
    h.fds[0]=fake_dma=memfd_create("nv12",MFD_CLOEXEC);
    foreign=memfd_create("foreign",MFD_CLOEXEC);
    assert(fake_dma>=0 && foreign>=0);
    assert(!ftruncate(fake_dma,bytes) && !ftruncate(foreign,bytes));
    h.fds[1]=alias1=dup(fake_dma);
    assert(alias1>=0 && vm_valid(&h) && vm_fd_size(foreign,bytes,false));
    h.fds[2]=memfd_create("meta",MFD_CLOEXEC);
    assert(h.fds[2]>=0 && !ftruncate(h.fds[2],meta));
    h.numFds=3; h.reserved_region_size=meta; h.total_size+=meta;
    for (int format : {HAL_PIXEL_FORMAT_YCbCr_420_888, HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED}) {
        h.droid_format=format;
        assert(vm_valid(&h));
#define BAD(change) do { Handle a=h; a.change; assert(!vm_valid(&a)); } while (0)
        BAD(numFds=2); BAD(numFds=4); BAD(num_planes=1); BAD(num_planes=3);
        BAD(droid_format=HAL_PIXEL_FORMAT_YV12); BAD(droid_format=HAL_PIXEL_FORMAT_BLOB);
        BAD(format=DRM_FORMAT_NV21); BAD(format_modifier=1); BAD(tiling=1);
        BAD(width=639); BAD(height=479); BAD(pixel_stride++); BAD(id=0);
        BAD(strides[0]--); BAD(strides[1]++); BAD(offsets[0]=1); BAD(offsets[1]--);
        BAD(sizes[0]++); BAD(sizes[1]--); BAD(sizes[1]=UINT32_MAX);
        BAD(total_size--); BAD(total_size++); BAD(reserved_region_size=UINT64_MAX);
        BAD(fds[0]=-1); BAD(fds[1]=-1); BAD(fds[0]=foreign); BAD(fds[1]=foreign);
        BAD(fds[2]=-1); BAD(fds[2]=alias1);
        for (uint64_t bit : {GRALLOC_USAGE_HW_CAMERA_WRITE, GRALLOC_USAGE_SW_READ_OFTEN,
                             GRALLOC_USAGE_SW_WRITE_OFTEN, GRALLOC_USAGE_HW_TEXTURE,
                             GRALLOC_USAGE_HW_COMPOSER, GRALLOC_USAGE_PROTECTED}) {
            BAD(usage^=bit);
            assert(!vm_alloc_ok(640,480,DRM_FORMAT_NV12,0,usage^bit,flags));
        }
        for (uint64_t bit : {BO_USE_CAMERA_WRITE, BO_USE_SW_READ_OFTEN, BO_USE_SW_WRITE_OFTEN,
                             BO_USE_TEXTURE, BO_USE_SCANOUT, BO_USE_PROTECTED}) {
            BAD(use_flags^=bit);
            assert(!vm_alloc_ok(640,480,DRM_FORMAT_NV12,0,usage,flags^bit));
        }
#undef BAD
    }
    assert(!ftruncate(h.fds[2],meta-1) && !vm_valid(&h));
    close(h.fds[2]); h.fds[2]=-1;
    h.numFds=2; h.reserved_region_size=0; h.total_size=bytes;
    assert(vm_valid(&h));
    assert(!ftruncate(fake_dma,y+y/2) && !vm_valid(&h));
    close(alias1); close(fake_dma); close(foreign);
    fake_dma=alias1=foreign=-1;
    puts("NV12 camera imports passed for flexible YUV and implementation-defined formats.");
}
static void jpeg_test() {
    constexpr uint32_t bytes=512*1024, meta=sizeof(cros_gralloc_buffer_metadata);
    constexpr uint64_t usage=0x20033;
    constexpr uint64_t flags=BO_USE_CAMERA_WRITE | BO_USE_SW_WRITE_OFTEN | BO_USE_SW_READ_OFTEN;
    constexpr int blob=HAL_PIXEL_FORMAT_BLOB;
    Handle h;
    h.format=DRM_FORMAT_R8; h.droid_format=blob; h.usage=usage; h.use_flags=flags;
    h.width=h.pixel_stride=h.strides[0]=h.sizes[0]=bytes; h.height=1;
    h.fds[0]=fake_dma=memfd_create("jpeg",MFD_CLOEXEC);
    assert(fake_dma>=0);
    assert(vm_alloc_ok(bytes,1,DRM_FORMAT_R8,0,usage,flags,blob));
    h.total_size=64*bytes;
    assert(!ftruncate(fake_dma,h.total_size));
#ifdef MID4X10_VM_CAMERA_DUMB
    assert(!vm_valid(&h));  // old 64-row padding
    h.total_size=bytes;
    assert(!ftruncate(fake_dma,bytes) && vm_valid(&h));
    constexpr uint64_t extra=(256ULL<<20)-bytes-meta;
    assert(vm_alloc_ok(bytes,1,DRM_FORMAT_R8,extra,usage,flags,blob));
    assert(!vm_alloc_ok(bytes,1,DRM_FORMAT_R8,extra+1,usage,flags,blob));
    assert(!vm_alloc_ok(bytes,1,DRM_FORMAT_R8,UINT64_MAX,usage,flags,blob));
    assert(!vm_alloc_ok(bytes,1,DRM_FORMAT_R8,0,usage,flags,0x38));  // Android R_8
    assert(!vm_alloc_ok(bytes,2,DRM_FORMAT_R8,0,usage,flags,blob));

    const backend original{drv_dumb_bo_create};
    driver drv{&original};
    vm_camera_backend(&drv);
    const auto create=drv.backend->bo_create;
    bo buffer;
    assert(!create(&buffer,bytes,1,DRM_FORMAT_R8,flags) && buffer.quirks==BO_QUIRK_DUMB32BPP);
    assert(create(&buffer,bytes,2,DRM_FORMAT_R8,flags)==-EINVAL);
    assert(create(&buffer,bytes,1,DRM_FORMAT_R8,flags|BO_USE_TEXTURE)==-EINVAL);
    buffer.quirks=0;
    assert(!create(&buffer,640,480,DRM_FORMAT_NV12,flags|BO_USE_TEXTURE) && !buffer.quirks);
    assert(!create(&buffer,bytes,1,DRM_FORMAT_R8,BO_USE_SW_READ_OFTEN) && !buffer.quirks);
    for (uint32_t w : {bytes-1,bytes+1,UINT32_MAX}) {
        assert(!vm_alloc_ok(w,1,DRM_FORMAT_R8,0,usage,flags,blob));
        assert(create(&buffer,w,1,DRM_FORMAT_R8,flags)==-EINVAL);
    }
    h.fds[1]=memfd_create("meta",MFD_CLOEXEC);
    h.numFds=2; h.reserved_region_size=meta; h.total_size+=meta;
    assert(h.fds[1]>=0 && !ftruncate(h.fds[1],meta) && vm_valid(&h));
#define BAD(change) do { Handle a=h; a.change; assert(!vm_valid(&a)); } while (0)
    BAD(width--); BAD(height++); BAD(pixel_stride++); BAD(offsets[0]++);
    BAD(strides[0]++); BAD(sizes[0]--); BAD(total_size++); BAD(fds[1]=fake_dma);
    for (uint64_t bit : {GRALLOC_USAGE_HW_CAMERA_WRITE, GRALLOC_USAGE_SW_READ_OFTEN,
                         GRALLOC_USAGE_SW_WRITE_OFTEN, GRALLOC_USAGE_HW_TEXTURE,
                         GRALLOC_USAGE_HW_COMPOSER, GRALLOC_USAGE_PROTECTED}) {
        BAD(usage^=bit);
        assert(!vm_alloc_ok(bytes,1,DRM_FORMAT_R8,0,usage^bit,flags,blob));
    }
    for (uint64_t bit : {BO_USE_CAMERA_WRITE, BO_USE_SW_READ_OFTEN, BO_USE_SW_WRITE_OFTEN,
                         BO_USE_TEXTURE, BO_USE_SCANOUT, BO_USE_PROTECTED}) {
        BAD(use_flags^=bit);
        assert(!vm_alloc_ok(bytes,1,DRM_FORMAT_R8,0,usage,flags^bit,blob));
    }
#undef BAD
    assert(!ftruncate(fake_dma,bytes-1) && !vm_valid(&h));
    assert(!ftruncate(fake_dma,bytes+1) && !vm_valid(&h));
    close(h.fds[1]);
    puts("Camera JPEG: 512 KiB allocation, DMA-BUF bounds, metadata and usage checks passed.");
#else
    assert(vm_valid(&h));
    assert(!vm_alloc_ok(bytes,1,DRM_FORMAT_R8,(256ULL<<20)-64*bytes-meta+1,usage,flags,blob));
    puts("Legacy R8 allocation retained 64-row padding.");
#endif
    close(fake_dma);
    fake_dma=-1;
}
int main() {
    jpeg_test();
    nv12_test();
    constexpr uint64_t cpu = BO_USE_SW_READ_OFTEN | BO_USE_SW_WRITE_OFTEN;
    yv12_test(0x33, cpu);
    yv12_test(0x933, cpu | BO_USE_TEXTURE);
    Handle h;
    int fd=h.fds[0]=memfd_create("test",MFD_CLOEXEC);
    assert(fd>=0 && ftruncate(fd,h.total_size)==0);
    assert(!vm_valid(&h));  // not a real dma-buf
    fake_dma=fd;
    assert(vm_valid(&h));
    assert(last_fence >= 0 && fcntl(last_fence, F_GETFD) == -1 && errno == EBADF);
    cros_gralloc_buffer buffer{h};
    assert(vm_same_buffer(&buffer,&h));
    sync_test(buffer);
    int meta=memfd_create("meta",MFD_CLOEXEC);
    assert(meta>=0 && ftruncate(meta,256)==0);
    h.numFds=2;h.fds[1]=meta;h.reserved_region_size=256;h.total_size+=256;
    assert(vm_valid(&h));
    assert(!vm_same_buffer(&buffer,&h));
#define REJECT(change) do { Handle a=h; a.change; assert(!vm_valid(&a)); } while (0)
    REJECT(num_planes=2); REJECT(format_modifier=1); REJECT(format=DRM_FORMAT_NV12);
    REJECT(format=DRM_FORMAT_RGB565); REJECT(droid_format=2); REJECT(usage=GRALLOC_USAGE_PROTECTED);
    REJECT(use_flags=BO_USE_PROTECTED); REJECT(numFds=1); REJECT(tiling=1); REJECT(width=0);
    REJECT(height=0); REJECT(width=UINT32_MAX); REJECT(height=UINT32_MAX); REJECT(strides[0]=128);
    REJECT(offsets[0]=1); REJECT(pixel_stride=1023); REJECT(sizes[0]=1); REJECT(total_size++);
    REJECT(total_size=1024); REJECT(reserved_region_size=257); REJECT(fds[1]=-1);
    assert(!ftruncate(fd,1024));
    assert(!vm_valid(&h));
    h.width=h.height=1;h.usage=0x33;h.strides[0]=h.sizes[0]=256;h.pixel_stride=64;
    h.total_size=64*64*4+256;
    assert(!ftruncate(fd,64*64*4));
    assert(vm_valid(&h));
    close(fd);close(meta);
    puts("Host checks passed: 1024x600, 1x1, metadata, alias, 21 negative layouts, truncated fd, non-DMA memfd.");
}
