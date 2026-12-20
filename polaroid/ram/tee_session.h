// Open a session to the QEMU diagnostic UUID only.
#pragma once
#include <linux/tee.h>
#include <stdint.h>
#include <sys/ioctl.h>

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
