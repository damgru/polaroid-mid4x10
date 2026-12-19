#include <sys/socket.h>
#include <unistd.h>
#include <cstdio>
#include <cerrno>
#include <cstdint>
#include <cassert>
#include <cstring>
#define CHECK(x) do { if (!(x)) return false; } while (0)
#include "../vhci_peer.h"
int main()
{
    int fd[2];
    assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, fd) == 0);
    uint8_t cmd[] = {1, 3, 12, 0}, out[64], event[] = {4, 14, 4, 1, 3, 12, 0};
    assert(write(fd[0], cmd, sizeof cmd) == sizeof cmd);
    assert(respond(fd[1]));
    assert(read(fd[0], out, sizeof out) == sizeof event && !memcmp(out, event, sizeof event));
    uint8_t acl[] = {2, 1, 32, 8, 0, 4, 0, 0x40, 0, 0, 0x55, 0xaa, 0xff};
    assert(write(fd[0], acl, sizeof acl) == sizeof acl);
    assert(respond(fd[1]));
    assert(read(fd[0], out, sizeof out) == sizeof acl && !memcmp(out, acl, sizeof acl));
    // Reject malformed lengths. A bad packet must not generate a response.
    cmd[3] = 1;
    acl[3] = 7;
    assert(write(fd[0], cmd, sizeof cmd) == sizeof cmd && !respond(fd[1]));
    assert(write(fd[0], acl, sizeof acl) == sizeof acl && !respond(fd[1]));
    assert(recv(fd[0], out, sizeof out, MSG_DONTWAIT) < 0 && errno == EAGAIN);
    close(fd[0]);
    close(fd[1]);
    puts("PASS VHCI peer host HCI reset + ACL, reject malformed lengths");
}
