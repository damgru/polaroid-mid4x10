// QEMU-only child. Resolve all these functions through the Android linker.
extern int getpid(void);
extern int getppid(void);
extern unsigned long getauxval(unsigned long);
extern int write(int, const void *, unsigned);
extern void _exit(int) __attribute__((noreturn));

#ifdef RADIO_TEST
extern int radio_ready(void);
#endif

void _start(void)
{
    static const char ok[] = "MIDB147PCE51: Bionic ARM child ready\n";
    // AT_HWCAP bit 12 is NEON on ARM. AT_PAGESZ is 6.
    if (getpid() <= 1 || getppid() != 1 || !(getauxval(16) & (1UL << 12)) ||
        getauxval(6) != 4096)
        _exit(1);
#ifdef RADIO_TEST
    static const char radio[] = "MIDB147PCE51: RTL modules loaded, nl80211 and HCI ready\n";
    if (!radio_ready() || write(1, radio, sizeof(radio) - 1) != sizeof(radio) - 1)
        _exit(3);
#endif
#ifdef BLUETOOTH_TEST
    extern int bluetooth_ready(void);
    if (!bluetooth_ready())
        _exit(9);
#endif
#ifdef NETWORK_TEST
    extern int network_ready(void);
    if (!network_ready())
        _exit(8);
#endif
#ifdef APEX_TEST
    extern int apex_ready(void);
    if (!apex_ready())
        _exit(14);
#endif
#ifdef USB_TEST
    extern int usb_ready(void);
    if (!usb_ready())
        _exit(13);
#endif
#ifdef INPUT_TEST
    extern int input_ready(void);
    if (!input_ready())
        _exit(10);
#endif
#ifdef HEALTH_TEST
    extern int health_ready(void);
    if (!health_ready())
        _exit(12);
#endif
#ifdef SENSOR_TEST
    extern int sensor_ready(void);
    if (!sensor_ready())
        _exit(11);
#endif
#ifdef AUDIO_TEST
    extern int audio_ready(void);
    if (!audio_ready())
        _exit(7);
#endif
#ifdef VIDEO_TEST
    extern int video_ready(void);
    if (!video_ready())
        _exit(6);
#endif
#ifdef MESA_TEST
    extern int mesa_ready(void);
    if (!mesa_ready())
        _exit(5);
#endif
#ifdef VKMS_PRIME_TEST
    extern int vkms_prime_ready(void);
    if (!vkms_prime_ready())
        _exit(15);
#endif
#if defined(CAMERA_PROVIDER_TEST) && defined(CAMERA_GRALLOC)
    // Keep the display probe's minigbm singleton and DRM file out of
    // both Binder processes. They must import GEM handles independently.
    extern int fork(void);
    extern int waitpid(int, int *, int);
    extern int chown(const char *, unsigned, unsigned);
    int display_pid = fork();
    if (display_pid < 0) _exit(17);
    if (!display_pid) {
#endif
#ifdef DISPLAY_TEST
    extern int display_ready(void);
    if (!display_ready())
        _exit(4);
#endif
#ifdef CAMERA_CLIENT
    extern int camera_client(void);
    if (!camera_client())
        _exit(16);
#endif
#if defined(CAMERA_PROVIDER_TEST) && defined(CAMERA_GRALLOC)
        _exit(0);
    }
    int status;
    if (waitpid(display_pid, &status, 0) != display_pid || status ||
        chown("/dev/dri/card0", 1000, 1000)) _exit(17);
#endif
#ifdef CAMERA_PROVIDER_TEST
#ifdef CAMERA_GRALLOC
    extern int setenv(const char *, const char *, int);
    if (setenv("MID_CAMERA_CAPTURE", "1", 1)) _exit(17);
#ifdef CAMERA_JPEG
    if (setenv("MID_CAMERA_JPEG", "1", 1)) _exit(17);
#endif
#ifdef CAMERA_FENCES
    if (setenv("MID_CAMERA_FENCES", "1", 1)) _exit(17);
#endif
#endif
    extern int camera_provider_ready(void);
    if (!camera_provider_ready())
        _exit(17);
#endif
#ifdef AVC_CHAIN
    extern int avc_chain_ready(void);
    if (!avc_chain_ready())
        _exit(7);
#elif defined(AVC_TEST)
    extern int avc_ready(void);
    if (!avc_ready())
        _exit(7);
#endif
    _exit(write(1, ok, sizeof(ok) - 1) == sizeof(ok) - 1 ? 0 : 2);
}
