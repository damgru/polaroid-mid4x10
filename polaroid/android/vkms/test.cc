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
constexpr int HAL_PIXEL_FORMAT_BLOB=33;
constexpr uint32_t DRM_FORMAT_FLEX_IMPLEMENTATION_DEFINED=0x100;
static uint32_t cros_gralloc_convert_format(int n) {
    switch (n) {
        case 1:return DRM_FORMAT_ABGR8888;
        case 2:return DRM_FORMAT_XBGR8888;
        case 3:return DRM_FORMAT_BGR888;
        case 4:return DRM_FORMAT_RGB565;
        case 5:return DRM_FORMAT_ARGB8888;
        case 33:return DRM_FORMAT_R8;
        case 34:return DRM_FORMAT_FLEX_IMPLEMENTATION_DEFINED;
        default:return 0;
    }
}
struct cros_gralloc_buffer_metadata { char data[256]; };
struct Handle {
    int numFds=1, fds[2]={-1,-1};
    uint32_t num_planes=1, width=1024, height=600, format=DRM_FORMAT_ABGR8888,
        tiling=0, offsets[1]={0}, strides[1]={4096}, sizes[1]={4096*600}, pixel_stride=1024, id=1;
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
static int fake_dma=-1;
static int last_fence = -1;
static int export_for_test(int fd, unsigned long op, dma_buf_export_sync_file *snapshot) {
    assert(op == DMA_BUF_IOCTL_EXPORT_SYNC_FILE && snapshot->flags == DMA_BUF_SYNC_READ);
    if (fd != fake_dma) return ioctl(fd, op, snapshot);
    last_fence = snapshot->fd = dup(fd);
    return last_fence < 0 ? -1 : 0;
}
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
int main() {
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
