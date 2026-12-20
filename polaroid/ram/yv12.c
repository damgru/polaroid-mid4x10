// Disposable Android 17 ARM VM. Synthetic YV12 through the app EGL import path.
#include <android/hardware_buffer.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { dprintf(1, "FAIL line=%d %s egl=%x gl=%x\n", \
    __LINE__, #x, eglGetError(), glGetError()); return 1; } } while (0)

static GLuint compile(GLenum type, const char *src)
{
    GLuint shader = glCreateShader(type);
    glShaderSource(shader, 1, &src, NULL);
    glCompileShader(shader);
    GLint ok = 0;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    return ok ? shader : 0;
}

int main(int argc, char **argv)
{
    int swap = argc == 2 && !strcmp(argv[1], "swap");
    // Run as shell. UID 0/graphics can use another winsys and mask regressions.
    CHECK(geteuid() == 2000 && (argc == 1 || swap));
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    CHECK(display != EGL_NO_DISPLAY && eglInitialize(display, NULL, NULL));
    EGLint config_attrs[] = { EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8,
        EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE };
    EGLConfig config;
    EGLint count = 0;
    CHECK(eglChooseConfig(display, config_attrs, &config, 1, &count) && count == 1);
    EGLint size[] = { EGL_WIDTH, 2, EGL_HEIGHT, 2, EGL_NONE };
    EGLSurface target = eglCreatePbufferSurface(display, config, size);
    EGLint version[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    EGLContext context = eglCreateContext(display, config, EGL_NO_CONTEXT, version);
    CHECK(target != EGL_NO_SURFACE && context != EGL_NO_CONTEXT);
    CHECK(eglMakeCurrent(display, target, target, context));
    CHECK(strstr((const char *)glGetString(GL_RENDERER), "softpipe"));
    CHECK(strstr((const char *)glGetString(GL_EXTENSIONS), "GL_OES_EGL_image_external"));
    PFNEGLGETNATIVECLIENTBUFFERANDROIDPROC native = (void *)eglGetProcAddress("eglGetNativeClientBufferANDROID");
    PFNEGLCREATEIMAGEKHRPROC create = (void *)eglGetProcAddress("eglCreateImageKHR");
    PFNEGLDESTROYIMAGEKHRPROC destroy = (void *)eglGetProcAddress("eglDestroyImageKHR");
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC bind = (void *)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    CHECK(native && create && destroy && bind);
    GLuint vs = compile(GL_VERTEX_SHADER,
        "attribute vec2 p; void main(){gl_Position=vec4(p,0.,1.);}");
    GLuint fs = compile(GL_FRAGMENT_SHADER,
        "#extension GL_OES_EGL_image_external : require\n"
        "precision mediump float; uniform samplerExternalOES tex;"
        "void main(){gl_FragColor=texture2D(tex,gl_FragCoord.xy*vec2(160./384.,0.5));}");
    CHECK(vs && fs);
    GLuint program = glCreateProgram();
    glAttachShader(program, vs);
    glAttachShader(program, fs);
    glBindAttribLocation(program, 0, "p");
    glLinkProgram(program);
    GLint ok = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    CHECK(ok);
    glUseProgram(program);
    glViewport(0, 0, 2, 2);
    const GLfloat quad[] = {-1,-1, 1,-1, -1,1, 1,1};
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, quad);
    glEnableVertexAttribArray(0);
    CHECK(glGetError() == GL_NO_ERROR);
    AHardwareBuffer_Desc desc = {.width=384, .height=192, .layers=1,
        .format=0x32315659, /* platform YV12 */ .usage=0x933};
    for (int frame = 0; frame < 4; frame++) {
        AHardwareBuffer *buffer = NULL;
        CHECK(AHardwareBuffer_allocate(&desc, &buffer) == 0 && buffer);
        AHardwareBuffer_Planes planes;
        CHECK(!AHardwareBuffer_lockPlanes(buffer, AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN,
                                         -1, NULL, &planes));
        CHECK(planes.planeCount == 3);
        for (int i = 0; i < 3; i++) {
            AHardwareBuffer_Plane p = planes.planes[i];
            int channel = (swap && i) ? 3 - i : i;
            int sub = i ? 2 : 1;
            CHECK(p.data && p.pixelStride == 1 && p.rowStride == 384u / sub);
            for (int y = 0; y < 192 / sub; y++) {
                uint8_t *row = (uint8_t *)p.data + y * p.rowStride;
                memset(row, 0, p.rowStride);
                for (int x = 0; x < 320 / sub; x++) {
                    int q = (x * sub / 160) + 2 * (y * sub / 96);
                    row[x] = 32 + 48 * ((frame + channel + q) % 4);
                }
            }
        }
        CHECK(AHardwareBuffer_unlock(buffer, NULL) == 0);
        EGLClientBuffer client = native(buffer);
        CHECK(client);
        EGLint attrs[] = { EGL_IMAGE_PRESERVED_KHR, EGL_TRUE, EGL_NONE };
        EGLImageKHR image = create(display, EGL_NO_CONTEXT, EGL_NATIVE_BUFFER_ANDROID, client, attrs);
        CHECK(image != EGL_NO_IMAGE_KHR);
        GLuint tex;
        glGenTextures(1, &tex);
        glBindTexture(GL_TEXTURE_EXTERNAL_OES, tex);
        glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        bind(GL_TEXTURE_EXTERNAL_OES, image);
        CHECK(glGetError() == GL_NO_ERROR);
        glClearColor(0,0,0,0);
        glClear(GL_COLOR_BUFFER_BIT);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        CHECK(glGetError() == GL_NO_ERROR);
        uint8_t rgba[4][4] = {0};
        const int expected[4][4] = {{19,37,0,255},{151,35,75,255},{0,190,227,255},{110,255,0,255}};
        glReadPixels(0, 0, 2, 2, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
        CHECK(glGetError() == GL_NO_ERROR);
        for (int q = 0; q < 4; q++)
            for (int c = 0; c < 4; c++)
                CHECK(abs(rgba[q][c] - expected[(q + frame) % 4][c]) <= (c == 3 ? 0 : 6));
        glDeleteTextures(1, &tex);
        CHECK(destroy(display, image));
        AHardwareBuffer_release(buffer);
        dprintf(1, "FRAME %d\n", frame);
    }
    CHECK(!swap);
    dprintf(1, "PASS YV12_EGL_RGB\n");
    return 0;
}
