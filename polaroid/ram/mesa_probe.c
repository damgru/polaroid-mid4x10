// QEMU-only loader test. No DRM hardware or EGL display is assumed.
#include <dlfcn.h>
#include <string.h>
#include <unistd.h>

static void report(const char *text)
{
    if (text)
        write(1, text, strlen(text));
    write(1, "\n", 1);
}

int mesa_ready(void)
{
    void *egl = dlopen("/vendor/lib/egl/libEGL_mid4x10.so", RTLD_NOW | RTLD_LOCAL);
    if (!egl) goto failed;
    const char *(*query)(void *, int) = dlsym(egl, "eglQueryString");
    void *(*lookup)(const char *) = dlsym(egl, "eglGetProcAddress");
    if (!query || !lookup) goto failed;
    const char *extensions = query(NULL, 0x3055); // EGL_NO_DISPLAY, EGL_EXTENSIONS
    if (!extensions || !strstr(extensions, "EGL_EXT_client_extensions") ||
        !lookup("eglGetPlatformDisplayEXT")) {
        report("EGL client extensions missing");
        return 0;
    }
    void *es1 = dlopen("/vendor/lib/egl/libGLESv1_CM_mid4x10.so", RTLD_NOW | RTLD_LOCAL);
    if (!es1 || !dlsym(es1, "glMatrixMode")) goto failed;
    void *es2 = dlopen("/vendor/lib/egl/libGLESv2_mid4x10.so", RTLD_NOW | RTLD_LOCAL);
    if (!es2 || !dlsym(es2, "glCreateShader") || !dlsym(es2, "glDrawArrays")) goto failed;
    report("Mesa EGL client and GLES1/GLES2 exports ready");
    return 1;
failed:
    report(dlerror());
    return 0;
}
