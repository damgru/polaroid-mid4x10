#pragma once

// The audio server process can start long before ActivityManager allows
// AudioPolicyService to finish registration. Init bounds the entire probe.
static void wait_services(void)
{
    unsigned checks = 0;
    for (;;) {
        int flinger = available("media.audio_flinger");
        int policy = available("media.audio_policy");
        if (flinger && policy)
            break;
        if (checks++ % 12 == 0)
            LOG("waiting for AudioTrack services flinger=%d policy=%d", flinger, policy);
        sleep(5);
    }
    LOG("native audio services present");
#ifdef PLAYBACK
    // Wait for the framework AudioService to initialize the native permission controller.
    while (!available("audio"))
        sleep(5);
    LOG("framework audio service present");
    alarm(240);
#endif
}
