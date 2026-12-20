// QEMU only. A complete reconnect for every serialized Android HAL call.
#include "tee_session.h"
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

int hal_exchange(int fd, const uint8_t *input, size_t len, uint8_t *output, size_t capacity)
{
    uint32_t session;
    const int large = capacity == 2048 && len >= 3 && len <= 1024;
    const int key = capacity == 1024 && len >= 3 && len <= 512;
    const int probe = capacity == 64 && (len == 3 || len == 4 || len == 41 || len == 45 || len == 69);
    if (!input || !output || (!large && !key && !probe) || !open_session(fd, &session))
        return -1;
    int result = -1;
    struct tee_ioctl_shm_alloc_data shm = {.size = 4096};
    int mem = ioctl(fd, TEE_IOC_SHM_ALLOC, &shm);
    if (mem >= 0) {
        uint8_t *page = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mem, 0);
        if (page != MAP_FAILED) {
            memcpy(page, input, len);
            _Alignas(8) uint8_t storage[sizeof(struct tee_ioctl_invoke_arg) +
                                        2 * sizeof(struct tee_ioctl_param)] = {0};
            struct tee_ioctl_invoke_arg *call = (void *)storage;
            call->func = large ? 4 : key ? 3 : 1;
            call->session = session;
            call->num_params = 2;
            call->ret = UINT32_MAX;
            call->params[0] = (struct tee_ioctl_param){TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INPUT, 0, len, shm.id};
            call->params[1] = (struct tee_ioctl_param){TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_OUTPUT, 1024, capacity, shm.id};
            struct tee_ioctl_buf_data buf = {.buf_ptr = (uintptr_t)call, .buf_len = sizeof(storage)};
            if (!ioctl(fd, TEE_IOC_INVOKE, &buf) && !call->ret && call->ret_origin == 4 &&
                call->params[1].b >= 2 && call->params[1].b <= capacity) {
                result = (int)call->params[1].b;
                memcpy(output, page + 1024, result);
            }
            memset_explicit(page, 0, 1024 + capacity);
            if (munmap(page, 4096))
                result = -1;
        }
        if (close(mem))
            result = -1;
    }
    struct tee_ioctl_close_session_arg end = {.session = session};
    return ioctl(fd, TEE_IOC_CLOSE_SESSION, &end) ? -1 : result;
}

// Test-only OP-TEE command. No client-supplied boot data or keys.
int verify_ended(int fd, int expected)
{
    uint32_t session;
    if (!open_session(fd, &session))
        return 0;
    struct tee_ioctl_invoke_arg call = {.func = 2, .session = session, .ret = UINT32_MAX};
    struct tee_ioctl_buf_data buf = {.buf_ptr = (uintptr_t)&call, .buf_len = sizeof(call)};
    // BAD_STATE means that the fixed test input was accepted before
    // earlyBootEnded. Unsupported commands and transport failures fail.
    uint32_t wanted = expected ? 0 : 0xffff0007u;
    int ok = !ioctl(fd, TEE_IOC_INVOKE, &buf) && call.ret == wanted && call.ret_origin == 4;
    struct tee_ioctl_close_session_arg end = {.session = session};
    return !ioctl(fd, TEE_IOC_CLOSE_SESSION, &end) && ok;
}
