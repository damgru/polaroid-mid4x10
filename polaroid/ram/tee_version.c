/* Compile-only userspace ABI probe. No executable, ioctl, or device access. */
#include <linux/tee.h>
_Static_assert(sizeof(void *) == 4, "requires ARM32");
_Static_assert(sizeof(struct tee_ioctl_version_data) == 12, "version data size");
_Static_assert(__builtin_offsetof(struct tee_ioctl_version_data, impl_id) == 0, "impl id");
_Static_assert(__builtin_offsetof(struct tee_ioctl_version_data, impl_caps) == 4, "impl caps");
_Static_assert(__builtin_offsetof(struct tee_ioctl_version_data, gen_caps) == 8, "gen caps");
_Static_assert(TEE_IMPL_ID_OPTEE == 1 && TEE_GEN_CAP_GP == 1, "OP-TEE / GP");
_Static_assert(TEE_IOC_VERSION == 0x800ca400u, "version query encoding");
