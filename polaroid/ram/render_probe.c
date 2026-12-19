// QEMU only. Verify GLES rendering into a linear minigbm RGBA buffer.
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#ifdef IMPORT_FRAME
#include <EGL/eglext.h>
#include <GLES2/gl2ext.h>
#include <drm_fourcc.h>
#endif
#include <linux/dma-buf.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Render failure at %d: %s (EGL %#x)\n", __LINE__, #test, eglGetError()); \
    return 0; \
} } while (0)

static GLuint compile(GLenum type, const char *source)
{
    GLuint shader = glCreateShader(type);
    CHECK(shader);
    glShaderSource(shader, 1, &source, NULL);
    glCompileShader(shader);
    GLint ok = 0;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    CHECK(ok);
    return shader;
}

int render_prime(int fd, int width, int height)
{
    CHECK(width == 1024 && height == 600);
#if !defined(IMPORT_FRAME) || defined(NATIVE_WINDOW_TEST)
    CHECK(setenv("MESA_ANDROID_NO_KMS_SWRAST", "true", 1) == 0);
#endif
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    CHECK(display != EGL_NO_DISPLAY);
    CHECK(eglInitialize(display, NULL, NULL));
    CHECK(eglBindAPI(EGL_OPENGL_ES_API));
#ifdef NATIVE_WINDOW_TEST
    extern int test_window(EGLDisplay);
    CHECK(test_window(display));
#endif
    const EGLint request[] = {
        EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE
    };
    EGLConfig config;
    EGLint count = 0;
    CHECK(eglChooseConfig(display, request, &config, 1, &count) && count == 1);
    const EGLint size[] = {EGL_WIDTH, width, EGL_HEIGHT, height, EGL_NONE};
    EGLSurface surface = eglCreatePbufferSurface(display, config, size);
    CHECK(surface != EGL_NO_SURFACE);
    const EGLint version[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext context = eglCreateContext(display, config, EGL_NO_CONTEXT, version);
    CHECK(context != EGL_NO_CONTEXT);
    CHECK(eglMakeCurrent(display, surface, surface, context));
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    CHECK(renderer && strstr(renderer, "softpipe"));

#ifdef IMPORT_FRAME
    PFNEGLCREATEIMAGEKHRPROC create = (PFNEGLCREATEIMAGEKHRPROC)eglGetProcAddress("eglCreateImageKHR");
    PFNEGLDESTROYIMAGEKHRPROC destroy = (PFNEGLDESTROYIMAGEKHRPROC)eglGetProcAddress("eglDestroyImageKHR");
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC bind_image =
        (PFNGLEGLIMAGETARGETTEXTURE2DOESPROC)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    CHECK(create && destroy && bind_image);
    CHECK(strstr(eglQueryString(display, EGL_EXTENSIONS), "EGL_EXT_image_dma_buf_import"));
    const EGLint attr[] = {
        EGL_WIDTH, width, EGL_HEIGHT, height, EGL_LINUX_DRM_FOURCC_EXT, DRM_FORMAT_ABGR8888,
        EGL_DMA_BUF_PLANE0_FD_EXT, fd, EGL_DMA_BUF_PLANE0_PITCH_EXT, width * 4,
        EGL_DMA_BUF_PLANE0_OFFSET_EXT, 0, EGL_NONE
    };
    EGLImageKHR image = create(display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, attr);
    CHECK(image != EGL_NO_IMAGE_KHR);
    GLuint texture, framebuffer;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    bind_image(GL_TEXTURE_2D, image);
    CHECK(glGetError() == GL_NO_ERROR);
    glGenFramebuffers(1, &framebuffer);
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    CHECK(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE);
#endif

    GLuint vertex = compile(GL_VERTEX_SHADER,
        "attribute vec2 p; void main(){ gl_Position=vec4(p,0.,1.); }");
    GLuint fragment = compile(GL_FRAGMENT_SHADER,
        "precision mediump float; void main(){ gl_FragColor=gl_FragCoord.y < 300."
        " ? vec4(1.,0.,0.,1.) : vec4(0.,1.,0.,1.); }");
    CHECK(vertex && fragment);
    GLuint program = glCreateProgram();
    glAttachShader(program, vertex);
    glAttachShader(program, fragment);
    glBindAttribLocation(program, 0, "p");
    glLinkProgram(program);
    GLint linked = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &linked);
    CHECK(linked);
    glUseProgram(program);
    glViewport(0, 0, width, height);
    glClearColor(0, 0, 1, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    const GLfloat left[] = {-1,-1, 0,-1, -1,1, 0,1};
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, left);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    CHECK(glGetError() == GL_NO_ERROR);

    size_t bytes = width * height * 4;
    struct dma_buf_sync sync;
#ifdef IMPORT_FRAME
    glFinish();
    glDeleteFramebuffers(1, &framebuffer);
    glDeleteTextures(1, &texture);
    CHECK(glGetError() == GL_NO_ERROR && destroy(display, image));
#else
    void *write_map = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    CHECK(write_map != MAP_FAILED);
    sync.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE;
    CHECK(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, write_map);
    sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE;
    CHECK(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    CHECK(munmap(write_map, bytes) == 0 && glGetError() == GL_NO_ERROR);
#endif
    glDeleteShader(vertex);
    glDeleteShader(fragment);
    glDeleteProgram(program);
    CHECK(eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
    CHECK(eglDestroyContext(display, context));
    CHECK(eglDestroySurface(display, surface));
    CHECK(eglTerminate(display));

    uint32_t *pixels = mmap(NULL, bytes, PROT_READ, MAP_SHARED, fd, 0);
    CHECK(pixels != MAP_FAILED);
    sync.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ;
    CHECK(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    unsigned mismatches = 0;
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            uint32_t expected = x >= width / 2 ? 0xffff0000u :
                                y < height / 2 ? 0xff0000ffu : 0xff00ff00u;
            mismatches += pixels[y * width + x] != expected;
        }
    }
    sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
    CHECK(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    CHECK(munmap(pixels, bytes) == 0);
    CHECK(!mismatches);
#ifdef IMPORT_FRAME
    dprintf(1, "DMA-BUF EGLImage framebuffer verified\n");
#endif
    dprintf(1, "Softpipe GLES2 1024x600 RGBA frame verified\n");
    return 1;
}
