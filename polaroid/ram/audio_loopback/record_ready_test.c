#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#define READY "debug.mid4x10.record_ready"
typedef int prop_info;
static int scenario, waits;
static const char *value;
static const prop_info *__system_property_find(const char *key)
{
    assert(!strcmp(key, READY));
    return scenario == 0 ? NULL : &scenario;
}
static void __system_property_read_callback(const prop_info *p,
                                            void (*callback)(void *, const char *, const char *,
                                                             uint32_t),
                                            void *cookie)
{
    assert(p == &scenario);
    callback(cookie, READY, value, 42 + waits);
    if (scenario == 5)
        value = "1";
}
static int __system_property_wait(const prop_info *p, uint32_t serial, uint32_t *next,
                                  const struct timespec *timeout)
{
    assert(p == &scenario && serial == 42 && timeout->tv_sec == 80 && !timeout->tv_nsec);
    *next = 43;
    waits++;
    if (scenario == 1)
        return 0;
    if (scenario == 2)
        value = "invalid";
    if (scenario == 3)
        value = "1";
    return 1;
}
#include "record_ready.h"
int main(void)
{
    for (scenario = 0; scenario <= 5; scenario++) {
        value = scenario == 4 ? "1" : "0";
        waits = 0;
        assert(wait_for_input() == (scenario >= 3));
        assert(waits == (scenario != 0 && scenario != 4));
    }
}
