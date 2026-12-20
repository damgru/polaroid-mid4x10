// QEMU-only test client. No KeyMint service registration or key material.
#include <linux/tee.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#define ORIGIN_TRUSTED_APP 4
#define BAD_PARAMETERS 0xffff0006u
#define SHORT_BUFFER 0xffff0010u

static int exchange(int fd, uint32_t session, int id, uint8_t *page,
                    unsigned cmd, uint8_t op, unsigned capacity, uint32_t expected)
{
    // CBOR [DeviceGetHardwareInfo, []] and final frame containing [HardwareTypeUnavailable, []].
    const uint8_t request[] = {0x82, op, 0x80};
    static const uint8_t unavailable[] = {0, 0x82, 0x38, 0x43, 0x80};
    // Final frame, success, DeviceGetHardwareInfo, version 0, SOFTWARE,
    // diagnostic name and author, timestamp token required.
    static const uint8_t info[] = {
        0, 0x82, 0, 0x81, 0x82, 0x11, 0x81, 0x85, 0, 0,
        0x6a, 'Q','E','M','U',' ','p','r','o','b','e',
        0x67, 'm','i','d','4','x','1','0', 0xf5,
    };
    const uint8_t *reply = cmd ? info : unavailable;
    size_t length = cmd ? sizeof(info) : sizeof(unavailable);
    uint8_t wanted[128];
    memset(wanted, 0xa5, sizeof(wanted));
    memcpy(wanted + 8, request, sizeof(request));
    memcpy(page, wanted, sizeof(wanted));
    if (!expected)
        memcpy(wanted + 32, reply, length);

    _Alignas(8) uint8_t storage[sizeof(struct tee_ioctl_invoke_arg) + 2 * sizeof(struct tee_ioctl_param)] = {0};
    struct tee_ioctl_invoke_arg *call = (void *)storage;
    call->func = cmd;
    call->session = session;
    call->num_params = 2;
    call->ret = UINT32_MAX;
    call->params[0] = (struct tee_ioctl_param){TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INPUT, 8, sizeof(request), id};
    call->params[1] = (struct tee_ioctl_param){TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_OUTPUT, 32, capacity, id};
    struct tee_ioctl_buf_data buf = {.buf_ptr = (uintptr_t)call, .buf_len = sizeof(storage)};
    return !ioctl(fd, TEE_IOC_INVOKE, &buf) && call->ret == expected && call->ret_origin == ORIGIN_TRUSTED_APP &&
           (expected == BAD_PARAMETERS || call->params[1].b == length) &&
           !memcmp(page, wanted, sizeof(wanted));
}

int wire_session(int fd)
{
    struct tee_ioctl_open_session_arg arg = {
        .uuid = {0x46, 0xee, 0xe5, 0x90, 0xcc, 0x4b, 0x48, 0x27,
                 0xb2, 0x73, 0x64, 0xca, 0x30, 0x5b, 0x3a, 0xe2},
        .clnt_login = TEE_IOCTL_LOGIN_PUBLIC, .ret = UINT32_MAX,
    };
    struct tee_ioctl_buf_data buf = {.buf_ptr = (uintptr_t)&arg, .buf_len = sizeof(arg)};
    if (ioctl(fd, TEE_IOC_OPEN_SESSION, &buf) || arg.ret)
        return 0;
    struct tee_ioctl_shm_alloc_data shm = {.size = 4096};
    int mem = ioctl(fd, TEE_IOC_SHM_ALLOC, &shm);
    if (mem < 0)
        return 0;
    uint8_t *page = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mem, 0);
    if (page == MAP_FAILED)
        return 0;
    // Unknown request, short buffer, exact and larger buffers in the same session.
    int ok = exchange(fd, arg.session, shm.id, page, 0, 0, 4, BAD_PARAMETERS) &&
             exchange(fd, arg.session, shm.id, page, 0, 0x11, 4, SHORT_BUFFER) &&
             exchange(fd, arg.session, shm.id, page, 0, 0x11, 5, 0) &&
             exchange(fd, arg.session, shm.id, page, 0, 0x11, 16, 0);
#ifdef INFO_TEST
    ok = ok && exchange(fd, arg.session, shm.id, page, 1, 0x13, 64, BAD_PARAMETERS) &&
         exchange(fd, arg.session, shm.id, page, 1, 0x11, 29, SHORT_BUFFER) &&
         exchange(fd, arg.session, shm.id, page, 1, 0x11, 30, 0) &&
         exchange(fd, arg.session, shm.id, page, 1, 0x11, 64, 0);
    static const char marker[] = "ARM32 KeyMintTa SOFTWARE information verified\n";
    if (ok && write(1, marker, sizeof(marker) - 1) != sizeof(marker) - 1)
        ok = 0;
#endif
    struct tee_ioctl_close_session_arg end = {.session = arg.session};
    return !munmap(page, 4096) && !close(mem) && !ioctl(fd, TEE_IOC_CLOSE_SESSION, &end) && ok;
}
