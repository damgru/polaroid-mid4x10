#if !defined(__arm__) || __ARM_ARCH != 7
#error Build the probe for ARMv7
#endif

/* Static JNI method with no Java arguments. No libc or JNI calls required. */
int Java_org_mid4x10_splitprobe_Native_pointerBits(void *env, void *cls)
{
    return sizeof(void *) * 8;
}
