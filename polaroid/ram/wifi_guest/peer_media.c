// Fixed WebView endpoint for the guarded diskless hwsim peer only.
#include <arpa/inet.h>
#include <errno.h>
#include <net/if.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#ifndef PEER_MEDIA_TEST
#include <peer_clip.h>
#define EVENT(name) puts("MEDIA " name)
#endif

static int decimal(const char **cursor, size_t *number)
{
    char *end;
    if (**cursor < '0' || **cursor > '9') return 0;
    errno = 0;
    *number = strtoul(*cursor, &end, 10);
    *cursor = end;
    return !errno;
}

// Only one range. A suffix longer than the clip covers the entire file.
static int interval(const char *range, size_t *first, size_t *last)
{
    if (strncasecmp(range, "bytes=", 6)) return 0;
    range += 6;
    if (*range == '-') {
        size_t length;
        ++range;
        if (!decimal(&range, &length) || !length || *range) return 0;
        *first = length < sizeof(clip) ? sizeof(clip) - length : 0;
    } else {
        if (!decimal(&range, first) || *range++ != '-') return 0;
        if (*range && (!decimal(&range, last) || *range)) return 0;
        if (*last >= sizeof(clip)) *last = sizeof(clip) - 1;
    }
    return *first <= *last;
}

static int send_all(int fd, const void *buf, size_t size)
{
    const unsigned char *data = buf;
    while (size) {
        ssize_t n = send(fd, data, size, MSG_NOSIGNAL);
        if (n <= 0) return 0;
        data += n;
        size -= n;
    }
    return 1;
}

// Only a full body written to the socket counts. Playback needs Android evidence.
static int respond(int fd, char *request)
{
    static const char get[] = "GET /fixture.webm HTTP/1.1\r\n";
    if (strncmp(request, get, sizeof(get) - 1)) return 0;
    char *host = NULL, *range = NULL, *line = request + sizeof(get) - 1;
    while (strcmp(line, "\r\n")) {
        char *end = strstr(line, "\r\n");
        if (!end) return 0;
        *end = 0;
        char *value = strchr(line, ':');
        if (!value || value == line || strcspn(line, " \t\r\n") < (size_t)(value - line)) return 0;
        *value++ = 0;
        value += strspn(value, " \t");
        size_t n = strlen(value);
        while (n && (value[n-1] == ' ' || value[n-1] == '\t')) value[--n] = 0;
        if (strpbrk(value, "\r\n")) return 0;
        if (!strcasecmp(line, "Host")) {
            if (host) return 0;
            host = value;
        } else if (!strcasecmp(line, "Range")) {
            if (range) return 0;
            range = value;
        } else if (!strcasecmp(line, "Transfer-Encoding") ||
                   (!strcasecmp(line, "Content-Length") && strcmp(value, "0"))) {
            return 0;
        }
        line = end + 2;
    }
    if (!host || strcmp(host, "192.0.2.3:18081")) return 0;

    size_t first = 0, last = sizeof(clip) - 1;
    char head[320], part[96] = "";
    if (range) {
        if (!interval(range, &first, &last)) {
            EVENT("range-rejected");
            int n = snprintf(head, sizeof(head), "HTTP/1.1 416 Range Not Satisfiable\r\n"
                             "Content-Range: bytes */%zu\r\nContent-Length: 0\r\n"
                             "Connection: close\r\n\r\n", sizeof(clip));
            if (n > 0 && (size_t)n < sizeof(head)) send_all(fd, head, n);
            return 0;
        }
        snprintf(part, sizeof(part), "Content-Range: bytes %zu-%zu/%zu\r\n", first, last, sizeof(clip));
    }
    size_t count = last - first + 1;
    int n = snprintf(head, sizeof(head), "HTTP/1.1 %s\r\n%sContent-Type: video/webm\r\n"
                     "Accept-Ranges: bytes\r\nCache-Control: no-store\r\nConnection: close\r\n"
                     "Content-Length: %zu\r\n\r\n", range ? "206 Partial Content" : "200 OK", part, count);
    if (range) EVENT("reply-206");
    else EVENT("reply-200");
    if (n <= 0 || (size_t)n >= sizeof(head) || !send_all(fd, head, n) ||
        !send_all(fd, clip + first, count)) {
        EVENT("write-failed");
        return 0;
    }
    if (count != sizeof(clip)) EVENT("partial-body");
    return count == sizeof(clip);
}

static time_t seconds(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return -1;
    return now.tv_sec;
}

static int transfer(int fd)
{
    struct timeval limit = {.tv_sec = 10};
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit)) ||
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit))) return 0;
    char data[8193];
    size_t used = 0;
    time_t start = seconds();
    while (used < sizeof(data) - 1 && start >= 0 && seconds() - start < 10) {
        ssize_t n = recv(fd, data + used, sizeof(data) - 1 - used, 0);
        if (n <= 0 || memchr(data + used, 0, n)) return 0;
        used += n;
        data[used] = 0;
        if (strstr(data, "\r\n\r\n")) {
            EVENT("headers");
            return respond(fd, data);
        }
    }
    return 0;
}

static int listener(int fd)
{
    struct ifreq r = {.ifr_name = "wlan0"};
    struct sockaddr_in local = {.sin_family = AF_INET};
    if (setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, "wlan0", sizeof("wlan0")) ||
        inet_pton(AF_INET, "192.0.2.3", &local.sin_addr) != 1) return -1;
    memcpy(&r.ifr_addr, &local, sizeof(local));
    if (ioctl(fd, SIOCSIFADDR, &r)) return -1;
    struct sockaddr_in mask = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(0xffffff00)};
    memcpy(&r.ifr_netmask, &mask, sizeof(mask));
    if (ioctl(fd, SIOCSIFNETMASK, &r)) return -1;
    local.sin_port = htons(18081);
    if (bind(fd, (void *)&local, sizeof(local)) || listen(fd, 4)) return -1;
    puts("PEER134 media listening");

    int complete = 0;
    time_t start = seconds();
    for (int i = 0; i < 32; ++i) {
        time_t now = seconds();
        if (start < 0 || now < start) return -1;
        int left = (complete ? 60 : 1200) - (now - start);
        struct pollfd p = {.fd = fd, .events = POLLIN};
        if (left <= 0 || poll(&p, 1, left * 1000) <= 0 || !(p.revents & POLLIN)) break;
        struct sockaddr_in from = {0};
        socklen_t len = sizeof(from);
        int conn = accept(fd, (void *)&from, &len);
        if (conn < 0) break;
        EVENT("accepted");
        if (len == sizeof(from) && from.sin_family == AF_INET &&
            from.sin_addr.s_addr == htonl(0xc0000202)) {
            EVENT("source-ok");
            if (transfer(conn) && !complete) {
                puts("PEER134 media complete");
                complete = 1;
                start = seconds();
            }
        }
        close(conn);
    }
    return complete ? 0 : -1;
}

int serve_media(void)
{
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    int status = listener(fd);
    close(fd);
    return status;
}
