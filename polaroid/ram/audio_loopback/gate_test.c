#include <stdio.h>
#include <assert.h>
#include <string.h>
#define LOG(...) ((void)0)
#define PLAYBACK
static unsigned now, alarms, first, second, framework;
static int available(const char *service)
{
    if (!strcmp(service, "media.audio_flinger"))
        return now >= first;
    if (!strcmp(service, "audio"))
        return now >= framework;
    assert(!strcmp(service, "media.audio_policy"));
    return now >= second;
}

static void sleep(unsigned s)
{
    assert(!alarms && s == 5 && now < 2200);
    now += s;
}

static void alarm(unsigned s)
{
    assert(now >= first && now >= second && s == 240);
    alarms++;
}

#include "gate.h"

static void run(unsigned f, unsigned p, unsigned exp)
{
    now = alarms = 0;
    first = f;
    second = p;
    wait_services();
    assert(now == exp && alarms == 1);
}
int main(void)
{
    run(0, 0, 0);
    framework = 905;
    run(0, 0, 905);
    framework = 0;
    run(116, 560, 560);
    run(1671, 0, 1675);
    run(0, 2061, 2065);
    puts("PASS simulated late registration in either order");
}
