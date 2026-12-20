// End the AudioTrack immediately after its last write. A track left running
// with an empty buffer can hit AudioFlinger's underrun retry limit.
static int stop_output(AAudioStream *stream, int total)
{
#ifdef AUDIO_POSITIONS
    struct timespec begin, finish;
    int start_clock = clock_gettime(CLOCK_MONOTONIC, &begin);
#endif
    aaudio_result_t stop = AAudioStream_requestStop(stream);
#ifdef AUDIO_POSITIONS
    int stop_clock = clock_gettime(CLOCK_MONOTONIC, &finish);
#endif
    LOG("AudioTrack frames=%d", total);
#ifdef AUDIO_POSITIONS
    if (!start_clock && !stop_clock)
        LOG("stop before=%lld after=%lld", (long long)begin.tv_sec * 1000000000 + begin.tv_nsec,
            (long long)finish.tv_sec * 1000000000 + finish.tv_nsec);
#endif
    aaudio_stream_state_t state = AAUDIO_STREAM_STATE_STOPPING;
    aaudio_result_t wait = stop;
    if (stop == AAUDIO_OK)
        wait = AAudioStream_waitForStateChange(stream, state, &state, 5000000000LL);

    // Legacy STOPPED is a client state. Closing the handle can mark the
    // track terminated before the mixer consumes its last partial buffer.
    // Keep the existing grace period here; only ALSA verifies delivery.
    if (wait == AAUDIO_OK && state == AAUDIO_STREAM_STATE_STOPPED) {
        unsigned remaining = 3;
        while (remaining)
            remaining = sleep(remaining);
    }
    aaudio_result_t closed = AAudioStream_close(stream);
    LOG("output stop=%d wait=%d state=%d close=%d", stop, wait, state, closed);
#ifdef AUDIO_POSITIONS
    CHECK(!start_clock && !stop_clock);
#endif
    CHECK(stop == AAUDIO_OK && wait == AAUDIO_OK && state == AAUDIO_STREAM_STATE_STOPPED);
    CHECK(closed == AAUDIO_OK);
    return 0;
}
