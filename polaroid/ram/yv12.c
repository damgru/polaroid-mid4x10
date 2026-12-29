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
    int padded = argc == 2 && !strcmp(argv[1], "padding");
    int width = padded ? 160 : 320, height = padded ? 96 : 192;
    int pitch = padded ? 192 : 384;
    int w = padded ? width : 2, h = padded ? height : 2;
    // Run as shell. UID 0/graphics can use another winsys and mask regressions.
    CHECK(geteuid() == 2000 && (argc == 1 || swap || padded));
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    CHECK(display != EGL_NO_DISPLAY && eglInitialize(display, NULL, NULL));
    EGLint config_attrs[] = { EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8,
        EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE };
    EGLConfig config;
    EGLint count = 0;
    CHECK(eglChooseConfig(display, config_attrs, &config, 1, &count) && count == 1);
    EGLint size[] = { EGL_WIDTH, w, EGL_HEIGHT, h, EGL_NONE };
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
        "uniform vec2 scale;"
        "void main(){gl_FragColor=texture2D(tex,gl_FragCoord.xy*scale);}");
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
    GLint scale = glGetUniformLocation(program, "scale");
    CHECK(scale >= 0);
    glUniform2f(scale, padded ? 1.f / w : 160.f / 384.f, 1.f / h);
    glViewport(0, 0, w, h);
    const GLfloat quad[] = {-1,-1, 1,-1, -1,1, 1,1};
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, quad);
    glEnableVertexAttribArray(0);
    CHECK(glGetError() == GL_NO_ERROR);
    AHardwareBuffer_Desc desc = {.width=padded ? width : pitch, .height=height, .layers=1,
        .format=0x32315659, /* platform YV12 */ .usage=0x933};
    static uint8_t rgba[160 * 96][4], reference[160 * 96][4];
    for (int pass = 0; pass < (padded ? 8 : 4); pass++) {
        int frame = padded ? pass / 2 : pass;
        int padding = padded && (pass & 1) ? 255 : 0;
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
            CHECK(p.data && p.pixelStride == 1 && p.rowStride == (unsigned)pitch / sub);
            for (int y = 0; y < height / sub; y++) {
                uint8_t *row = (uint8_t *)p.data + y * p.rowStride;
                memset(row, padding, p.rowStride);
                for (int x = 0; x < width / sub; x++) {
                    int q = (x * sub >= width / 2) + 2 * (y * sub >= height / 2);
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
        const int expected[4][4] = {{19,37,0,255},{151,35,75,255},{0,190,227,255},{110,255,0,255}};
        glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
        CHECK(glGetError() == GL_NO_ERROR);
        for (int i = 0; i < w * h; i++) {
            int q = (i % w >= w / 2) + 2 * (i / w >= h / 2);
            for (int c = 0; c < 4; c++)
                CHECK(abs(rgba[i][c] - expected[(q + frame) % 4][c]) <= (c == 3 ? 0 : 6));
        }
        if (padded) {
            if (padding) CHECK(!memcmp(rgba, reference, sizeof rgba));
            else memcpy(reference, rgba, sizeof rgba);
        }
        glDeleteTextures(1, &tex);
        CHECK(destroy(display, image));
        AHardwareBuffer_release(buffer);
        if (!padded || padding) dprintf(1, "FRAME %d\n", frame);
    }
    CHECK(!swap);
    dprintf(1, "PASS %s\n", padded ? "YV12_EGL_PADDING" : "YV12_EGL_RGB");
    return 0;
}
