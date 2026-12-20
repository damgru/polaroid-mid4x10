struct signal_state {
    uint32_t serial;
    int ready;
};

static void read_signal(void *cookie, const char *name, const char *value, uint32_t serial)
{
    (void)name;
    struct signal_state *state = cookie;
    state->serial = serial;
    state->ready = strcmp(value, "1") == 0;
}

// The shell gate creates a non-persistent property before either service starts.
// Wait on its serial so even a signal between reading and waiting is observed.
static int wait_for_input(void)
{
    const prop_info *p = __system_property_find(READY);
    if (!p)
        return 0;
    struct signal_state state = {0};
    __system_property_read_callback(p, read_signal, &state);
    if (!state.ready) {
        struct timespec timeout = {.tv_sec = 80};
        uint32_t next;
        if (!__system_property_wait(p, state.serial, &next, &timeout))
            return 0;
        __system_property_read_callback(p, read_signal, &state);
    }
    return state.ready;
}
