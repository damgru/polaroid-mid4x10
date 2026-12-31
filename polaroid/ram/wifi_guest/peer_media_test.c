// Exercise the complete binary responses over a private socket pair. No IP listener.
#include <assert.h>

#define PEER_MEDIA_TEST
static const char *event;
#define EVENT(name) (event = (name))
static const unsigned char clip[] = {0x1a, 0x45, 0xdf, 0xa3, 0, 0x0d, 0x0a, 0xff};
#include "peer_media.c"

#define GET "GET /fixture.webm HTTP/1.1\r\n"
#define HOST "Host: 192.0.2.3:18081\r\n"
#define REQUEST GET HOST
#define RANGE REQUEST "Range: bytes="

static void expect(const char *request, size_t size, int status, size_t first, size_t count)
{
    int pair[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    assert(send_all(pair[0], request, size));
    assert(!shutdown(pair[0], SHUT_WR));
    event = NULL;
    assert(transfer(pair[1]) == (count == sizeof(clip)));
    if (status) {
        const char *expected = status == 416 ? "range-rejected" : count < sizeof(clip) ?
            "partial-body" : status == 206 ? "reply-206" : "reply-200";
        assert(event && !strcmp(event, expected));
    } else {
        assert(!event || !strcmp(event, "headers"));
    }
    assert(!shutdown(pair[1], SHUT_WR));
    char response[512] = {0};
    ssize_t n = recv(pair[0], response, sizeof(response) - 1, MSG_WAITALL);
    close(pair[0]);
    close(pair[1]);
    if (status == 0) {
        assert(n == 0);
        return;
    }
    assert(n > 0);
    char *end = strstr(response, "\r\n\r\n");
    assert(end && n == (ssize_t)(end + 4 - response + count));
    assert(!memcmp(end + 4, clip + first, count));
    char field[64];
    snprintf(field, sizeof(field), "HTTP/1.1 %d ", status);
    assert(!strncmp(response, field, strlen(field)));
    snprintf(field, sizeof(field), "\r\nContent-Length: %zu\r\n", count);
    assert(strstr(response, field) && strstr(response, "\r\nConnection: close\r\n"));
    if (count) {
        assert(strstr(response, "\r\nContent-Type: video/webm\r\n"));
        assert(strstr(response, "\r\nAccept-Ranges: bytes\r\n"));
        assert(strstr(response, "\r\nCache-Control: no-store\r\n"));
    }
    if (status == 206) {
        snprintf(field, sizeof(field), "\r\nContent-Range: bytes %zu-%zu/8\r\n", first, first + count - 1);
        assert(strstr(response, field));
    } else if (status == 416) {
        assert(strstr(response, "\r\nContent-Range: bytes */8\r\n"));
    } else {
        assert(!strstr(response, "Content-Range:"));
    }
}

#define CHECK(req, code, start, size) expect(req, sizeof(req) - 1, code, start, size)
#define REJECT(req) CHECK(req, 0, 0, 0)

int main(void)
{
    CHECK(REQUEST "\r\n", 200, 0, 8);
    CHECK(RANGE "0-\r\n\r\n", 206, 0, 8);
    CHECK(RANGE "0-7\r\n\r\n", 206, 0, 8);
    CHECK(RANGE "3-\r\n\r\n", 206, 3, 5);
    CHECK(RANGE "2-4\r\n\r\n", 206, 2, 3);
    CHECK(RANGE "7-100\r\n\r\n", 206, 7, 1);
    CHECK(RANGE "-2\r\n\r\n", 206, 6, 2);
    CHECK(RANGE "-50\r\n\r\n", 206, 0, 8);
    CHECK(GET "range:\tbytes=0-0 \r\nhOst:192.0.2.3:18081\r\nUser-Agent: test\r\n\r\n", 206, 0, 1);
    CHECK(RANGE "8-\r\n\r\n", 416, 0, 0);
    CHECK(RANGE "7-1\r\n\r\n", 416, 0, 0);
    CHECK(RANGE "-0\r\n\r\n", 416, 0, 0);
    CHECK(RANGE "1-2,4-7\r\n\r\n", 416, 0, 0);
    CHECK(RANGE "0-18446744073709551616\r\n\r\n", 416, 0, 0);
    CHECK(RANGE "0-1bad\r\n\r\n", 416, 0, 0);
    REJECT(GET "\r\n");
    REJECT(GET "Host: localhost\r\n\r\n");
    REJECT(REQUEST HOST "\r\n");
    REJECT(REQUEST "Range: bytes=0-\r\nrAnge: bytes=2-\r\n\r\n");
    REJECT(REQUEST "Transfer-Encoding: chunked\r\n\r\n");
    REJECT(REQUEST "Content-Length: 1\r\n\r\n");
    REJECT(REQUEST "X: \0\r\n\r\n");
    REJECT(REQUEST "Range : bytes=0-\r\n\r\n");
    REJECT(REQUEST "\r\nextra");
    REJECT(REQUEST);
    REJECT("GET /index.html HTTP/1.1\r\n" HOST "\r\n");
    REJECT("POST /fixture.webm HTTP/1.1\r\n" HOST "\r\n");
    puts("PASS private WebM HTTP responses");
}
