// Fixed transactions only. The optional generated table lives in the private build.
struct exchange {
    const char *request;
    const unsigned char *response;
    size_t size;
};

#ifdef MID_WEBM
#include <peer_webm.h>
#else
static const unsigned char plain_reply[] = "HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n"
    "Content-Length: 8\r\nConnection: close\r\n\r\nmid4x10\n";
static const struct exchange exchanges[] = {
    {"GET /mid4x10 HTTP/1.0\r\n\r\n", plain_reply, sizeof(plain_reply) - 1},
};
#endif
#define EXCHANGE_COUNT (sizeof(exchanges) / sizeof(exchanges[0]))
