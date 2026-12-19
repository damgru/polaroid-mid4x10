// QEMU only. A synchronous ANativeWindow fixture with real CrOS gralloc buffers.
// Each eglSwapBuffers must deliver a new frame before the next dequeue.
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define CHECK(test)                                                                                \
    do {                                                                                           \
        if (!(test)) {                                                                             \
            dprintf(1, "Window failure at %d: %s (EGL %#x)\n", __LINE__, #test, eglGetError());    \
            return 0;                                                                              \
        }                                                                                          \
    } while (0)
#include <hardware/gralloc.h>
#include <system/window.h>
#include <unistd.h>
#include <poll.h>
static ANativeWindowBuffer bufs[3];
static int next, active, delivered, index_last = -1;
// The window and its three buffers outlive the EGL surface.
static void ref(struct android_native_base_t *p)
{
}
static int query(const ANativeWindow *w, int key, int *v)
{
    switch (key) {
    case NATIVE_WINDOW_WIDTH:
    case NATIVE_WINDOW_DEFAULT_WIDTH:
        *v = 1024;
        break;
    case NATIVE_WINDOW_HEIGHT:
    case NATIVE_WINDOW_DEFAULT_HEIGHT:
        *v = 600;
        break;
    case NATIVE_WINDOW_FORMAT:
        *v = HAL_PIXEL_FORMAT_RGBA_8888;
        break;
    case NATIVE_WINDOW_MIN_UNDEQUEUED_BUFFERS:
        *v = 1;
        break;
    default:
        return -1;
    }
    return 0;
}
static int perform(ANativeWindow *w, int key, ...)
{
    return 0;
}
static int swap(ANativeWindow *w, int interval)
{
    return 0;
}
static int dequeue(ANativeWindow *w, ANativeWindowBuffer **b, int *fd)
{
    if (active)
        return -1;
    *b = &bufs[next];
    *fd = -1;
    active = 1;
    return 0;
}
static int submit(ANativeWindow *w, ANativeWindowBuffer *b, int fd)
{
    if (!active || b != &bufs[next])
        return -1;
    if (fd >= 0) {
        struct pollfd pf = {.fd = fd, .events = POLLIN};
        int res = poll(&pf, 1, 1000);
        close(fd);
        if (res != 1 || !(pf.revents & POLLIN))
            return -1;
    }
    active = 0;
    index_last = next;
    next = (next + 1) % 3;
    delivered++;
    return 0;
}
static int cancel(ANativeWindow *w, ANativeWindowBuffer *b, int fd)
{
    if (fd >= 0)
        close(fd);
    active = 0;
    return 0;
}
int test_window(EGLDisplay d)
{
    const hw_module_t *module = NULL;
    CHECK(!hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module));
    alloc_device_t *allocator = NULL;
    CHECK(module && !gralloc_open(module, &allocator) && allocator);
    const gralloc_module_t *hal = (const gralloc_module_t *)module;
    const int usage = GRALLOC_USAGE_SW_READ_OFTEN | GRALLOC_USAGE_SW_WRITE_OFTEN |
                      GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_RENDER |
                      GRALLOC_USAGE_HW_COMPOSER;
    ANativeWindow w = {.common = {.magic = ANDROID_NATIVE_WINDOW_MAGIC,
                                  .version = sizeof(w),
                                  .incRef = ref,
                                  .decRef = ref},
                       .maxSwapInterval = 1,
                       .setSwapInterval = swap,
                       .query = query,
                       .perform = perform,
                       .dequeueBuffer = dequeue,
                       .queueBuffer = submit,
                       .cancelBuffer = cancel};
    for (int i = 0; i < 3; i++) {
        bufs[i] = (ANativeWindowBuffer){.common = {.magic = ANDROID_NATIVE_BUFFER_MAGIC,
                                                   .version = sizeof(bufs[i]),
                                                   .incRef = ref,
                                                   .decRef = ref},
                                        .width = 1024,
                                        .height = 600,
                                        .format = HAL_PIXEL_FORMAT_RGBA_8888,
                                        .usage = usage,
                                        .usage_deprecated = usage};
        CHECK(!allocator->alloc(allocator, 1024, 600, HAL_PIXEL_FORMAT_RGBA_8888, usage,
                                &bufs[i].handle, &bufs[i].stride));
    }
    EGLConfig c;
    EGLint n;
    EGLint cfg[] = {EGL_SURFACE_TYPE,
                    EGL_WINDOW_BIT,
                    EGL_RENDERABLE_TYPE,
                    EGL_OPENGL_ES2_BIT,
                    EGL_RED_SIZE,
                    8,
                    EGL_GREEN_SIZE,
                    8,
                    EGL_BLUE_SIZE,
                    8,
                    EGL_ALPHA_SIZE,
                    8,
                    EGL_NONE};
    CHECK(eglChooseConfig(d, cfg, &c, 1, &n) && n == 1);
    EGLSurface s = eglCreateWindowSurface(d, c, (EGLNativeWindowType)&w, NULL);
    CHECK(s != EGL_NO_SURFACE);
    EGLint attr[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext ctx = eglCreateContext(d, c, EGL_NO_CONTEXT, attr);
    CHECK(ctx != EGL_NO_CONTEXT);
    CHECK(eglMakeCurrent(d, s, s, ctx));
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    CHECK(renderer && strstr(renderer, "softpipe"));
    // An odd ring length forces each reused buffer to change color.

    for (int f = 0; f < 10; f++) {
        glClearColor(f & 1, !(f & 1), 0, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        CHECK(glGetError() == GL_NO_ERROR);
        CHECK(eglSwapBuffers(d, s));
        CHECK(delivered == f + 1 && index_last == f % 3);
        ANativeWindowBuffer *b = &bufs[index_last];
        void *ptr = NULL;
        CHECK(!hal->lock(hal, b->handle, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, 1024, 600, &ptr));
        CHECK(ptr && b->stride >= 1024);
        unsigned bad = 0;
        for (int y = 0; y < 600; y++)
            for (int x = 0; x < 1024; x++)
                bad += ((uint32_t *)ptr)[y * b->stride + x] != ((f & 1) ? 0xff0000ff : 0xff00ff00);
        CHECK(!hal->unlock(hal, b->handle));
        if (bad)
            dprintf(1, "native frame %d bad pixels=%u\n", f, bad);
        CHECK(!bad);
    }
    CHECK(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
    CHECK(eglDestroyContext(d, ctx));
    CHECK(eglDestroySurface(d, s));
    for (int i = 0; i < 3; i++)
        CHECK(!allocator->free(allocator, bufs[i].handle));
    CHECK(!gralloc_close(allocator));
    dprintf(1, "ANativeWindow synthetic queue: 10 verified frames over 3 real gralloc buffers\n");
    return 1;
}
