// QEMU-only test client. No KeyMint service registration or key material.
#include <fcntl.h>
#include <linux/tee.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#define ORIGIN_TRUSTED_APP 4
#define BAD_PARAMETERS 0xffff0006u
#define SHORT_BUFFER 0xffff0010u

static int invoke(int fd, uint32_t session, int id, unsigned cmd, unsigned request_size,
                  unsigned capacity, uint32_t expected, size_t length)
{
    _Alignas(8) uint8_t storage[sizeof(struct tee_ioctl_invoke_arg) + 2 * sizeof(struct tee_ioctl_param)] = {0};
    struct tee_ioctl_invoke_arg *call = (void *)storage;
    call->func = cmd;
    call->session = session;
    call->num_params = 2;
    call->ret = UINT32_MAX;
    call->params[0] = (struct tee_ioctl_param){TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INPUT, 8, request_size, id};
    call->params[1] = (struct tee_ioctl_param){TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_OUTPUT, 32, capacity, id};
    struct tee_ioctl_buf_data buf = {.buf_ptr = (uintptr_t)call, .buf_len = sizeof(storage)};
    return !ioctl(fd, TEE_IOC_INVOKE, &buf) && call->ret == expected && call->ret_origin == ORIGIN_TRUSTED_APP &&
           (expected == BAD_PARAMETERS || call->params[1].b == length);
}

#ifdef PARAMS_TEST
static int parameters(int fd, uint32_t session, int id, uint8_t *page, uint8_t nonce[32])
{
    const uint8_t request[] = {0x82, 0x18, 0x51, 0x80};
    // Final frame, success, GetSharedSecretParameters, empty seed, 32-byte nonce.
    const uint8_t prefix[] = {0, 0x82, 0, 0x81, 0x82, 0x18, 0x51, 0x81, 0x82, 0x40, 0x58, 0x20};
    uint8_t wanted[128];
    memset(wanted, 0xa5, sizeof(wanted));
    memcpy(wanted + 8, request, sizeof(request));
    memcpy(page, wanted, sizeof(wanted));
    if (!invoke(fd, session, id, 1, sizeof(request), 43, SHORT_BUFFER, 44) ||
        memcmp(page, wanted, sizeof(wanted)) ||
        !invoke(fd, session, id, 1, sizeof(request), 44, 0, 44))
        return 0;
    memcpy(nonce, page + 32 + sizeof(prefix), 32);
    memcpy(wanted + 32, prefix, sizeof(prefix));
    memcpy(wanted + 32 + sizeof(prefix), nonce, 32);
    if (memcmp(page, wanted, sizeof(wanted)) || !memcmp(nonce, (uint8_t[32]){0}, 32))
        return 0;
    memset(page + 32, 0xa5, 64);
    return invoke(fd, session, id, 1, sizeof(request), 64, 0, 44) && !memcmp(page, wanted, sizeof(wanted));
}
#endif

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

    return invoke(fd, session, id, cmd, sizeof(request), capacity, expected, length) &&
           !memcmp(page, wanted, sizeof(wanted));
}

static int open_session(int fd, uint32_t *session)
{
    struct tee_ioctl_open_session_arg arg = {
        .uuid = {0x46, 0xee, 0xe5, 0x90, 0xcc, 0x4b, 0x48, 0x27,
                 0xb2, 0x73, 0x64, 0xca, 0x30, 0x5b, 0x3a, 0xe2},
        .clnt_login = TEE_IOCTL_LOGIN_PUBLIC, .ret = UINT32_MAX,
    };
    struct tee_ioctl_buf_data buf = {.buf_ptr = (uintptr_t)&arg, .buf_len = sizeof(arg)};
    if (ioctl(fd, TEE_IOC_OPEN_SESSION, &buf) || arg.ret)
        return 0;
    *session = arg.session;
    return 1;
}

#ifdef BOOT_STATE_TEST
// Use a second file description and an independent mapping for each client.
static int other_client(const uint8_t expected[32])
{
    int fd = open("/dev/tee0", O_RDWR);
    uint32_t session;
    if (fd < 0 || !open_session(fd, &session))
        return 0;
    struct tee_ioctl_shm_alloc_data shm = {.size = 4096};
    int mem = ioctl(fd, TEE_IOC_SHM_ALLOC, &shm);
    if (mem < 0)
        return 0;
    uint8_t *page = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mem, 0);
    if (page == MAP_FAILED)
        return 0;
    uint8_t nonce[32];
    int ok = parameters(fd, session, shm.id, page, nonce) && !memcmp(nonce, expected, 32);
    struct tee_ioctl_close_session_arg end = {.session = session};
    return !munmap(page, 4096) && !close(mem) && !ioctl(fd, TEE_IOC_CLOSE_SESSION, &end) &&
           !close(fd) && ok;
}
#endif

int wire_session(int fd)
{
    uint32_t session;
    if (!open_session(fd, &session))
        return 0;
    struct tee_ioctl_shm_alloc_data shm = {.size = 4096};
    int mem = ioctl(fd, TEE_IOC_SHM_ALLOC, &shm);
    if (mem < 0)
        return 0;
    uint8_t *page = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mem, 0);
    if (page == MAP_FAILED)
        return 0;
    // Unknown request, short buffer, exact and larger buffers in the same session.
    int ok = exchange(fd, session, shm.id, page, 0, 0, 4, BAD_PARAMETERS) &&
             exchange(fd, session, shm.id, page, 0, 0x11, 4, SHORT_BUFFER) &&
             exchange(fd, session, shm.id, page, 0, 0x11, 5, 0) &&
             exchange(fd, session, shm.id, page, 0, 0x11, 16, 0);
#ifdef INFO_TEST
    ok = ok && exchange(fd, session, shm.id, page, 1, 0x13, 64, BAD_PARAMETERS) &&
         exchange(fd, session, shm.id, page, 1, 0x11, 29, SHORT_BUFFER) &&
         exchange(fd, session, shm.id, page, 1, 0x11, 30, 0) &&
         exchange(fd, session, shm.id, page, 1, 0x11, 64, 0);
    static const char marker[] = "ARM32 KeyMintTa SOFTWARE information verified\n";
    if (ok && write(1, marker, sizeof(marker) - 1) != sizeof(marker) - 1)
        ok = 0;
#endif
    struct tee_ioctl_close_session_arg end = {.session = session};
#ifdef BOOT_STATE_TEST
    uint8_t first[32];
    if (!ok || !parameters(fd, session, shm.id, page, first) || !other_client(first) ||
        munmap(page, 4096) || close(mem) || ioctl(fd, TEE_IOC_CLOSE_SESSION, &end) ||
        !other_client(first))
        return 0;
    static const char boot[] = "ARM32 KeyMintTa shared state survived last session close\n";
    return write(1, boot, sizeof(boot) - 1) == sizeof(boot) - 1;
#elif defined(PARAMS_TEST)
    uint8_t first[32], second[32];
    if (!ok || !parameters(fd, session, shm.id, page, first) ||
        ioctl(fd, TEE_IOC_CLOSE_SESSION, &end))
        return 0;
    if (!open_session(fd, &session))
        return 0;
    end.session = session;
    ok = parameters(fd, session, shm.id, page, second) && memcmp(first, second, 32);
    static const char params[] = "ARM32 KeyMintTa parameters verified across sessions\n";
    if (ok && write(1, params, sizeof(params) - 1) != sizeof(params) - 1)
        ok = 0;
#endif
    return !munmap(page, 4096) && !close(mem) && !ioctl(fd, TEE_IOC_CLOSE_SESSION, &end) && ok;
}
