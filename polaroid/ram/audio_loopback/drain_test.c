#include <assert.h>

typedef int AAudioStream;
typedef int aaudio_result_t;
typedef int aaudio_stream_state_t;
enum { AAUDIO_OK, AAUDIO_STREAM_STATE_STOPPING, AAUDIO_STREAM_STATE_STOPPED };
#define LOG(...) ((void)total)
#define CHECK(x) do { if (!(x)) return 1; } while (0)

static int step, stop_result, wait_result, next_state, close_result;

static int AAudioStream_requestStop(AAudioStream *s)
{
    assert(s && ++step == 1);
    return stop_result;
}

static int AAudioStream_waitForStateChange(AAudioStream *s, int state, int *next, long long timeout)
{
    assert(s && ++step == 2 && state == AAUDIO_STREAM_STATE_STOPPING && timeout == 5000000000LL);
    *next = next_state;
    return wait_result;
}

static unsigned sleep(unsigned seconds)
{
    assert(++step == 3 && seconds == 3);
    return 0;
}

static int AAudioStream_close(AAudioStream *s)
{
    assert(s);
    ++step;
    return close_result;
}

#include "drain.h"

static void test(int stop, int wait, int state, int close, int result, int steps)
{
    AAudioStream stream = 0;
    step = 0;
    stop_result = stop;
    wait_result = wait;
    next_state = state;
    close_result = close;
    assert(stop_output(&stream, 44100) == result && step == steps);
}

int main(void)
{
    test(0, 0, AAUDIO_STREAM_STATE_STOPPED, 0, 0, 4);
    test(-1, 0, AAUDIO_STREAM_STATE_STOPPED, 0, 1, 2);
    test(0, -1, AAUDIO_STREAM_STATE_STOPPING, 0, 1, 3);
    test(0, 0, AAUDIO_STREAM_STATE_STOPPING, 0, 1, 3);
    test(0, 0, AAUDIO_STREAM_STATE_STOPPED, -1, 1, 4);
    return 0;
}
