#define TA_UUID { 0x46eee590, 0xcc4b, 0x4827, { 0xb2, 0x73, 0x64, 0xca, 0x30, 0x5b, 0x3a, 0xe2 } }
#ifdef MID4X10_BOOT_STATE
// Serialize calls into the shared Rust instance. Never set TA_FLAG_CONCURRENT.
#define TA_FLAGS (TA_FLAG_SINGLE_INSTANCE | TA_FLAG_MULTI_SESSION | \
                  TA_FLAG_INSTANCE_KEEP_ALIVE | TA_FLAG_INSTANCE_KEEP_CRASHED)
#else
#define TA_FLAGS 0
#endif
#define TA_STACK_SIZE (64 * 1024)
#define TA_DATA_SIZE (256 * 1024)
#define TA_VERSION "1.0"
#define TA_DESCRIPTION "QEMU ARM32 KeyMint wire diagnostic"
