// A standalone shell client has no app runtime to start Binder callbacks.
#include <binder/ProcessState.h>

extern "C" void start_pool()
{
    android::ProcessState::self()->startThreadPool();
}
