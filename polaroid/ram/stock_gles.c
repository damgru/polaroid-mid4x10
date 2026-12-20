// ARMv7 Android 5.1.1 control. Offscreen only, no window or device configuration.
#include <EGL/egl.h>
#include <GLES2/gl2.h>

#include <stdint.h>
#include <string.h>
#include <unistd.h>

#define REPORT(s) ((void)write(1, s "\n", sizeof(s)))
#define CHECK(test) do { if (!(test)) { REPORT("FAIL " #test); _exit(1); } } while (0)

enum { WIDTH = 1024, HEIGHT = 600 };
static unsigned char pixels[HEIGHT][WIDTH][4];

static GLuint compile(GLenum type, const char *src)
{
    GLuint shader = glCreateShader(type);
    CHECK(shader);
    glShaderSource(shader, 1, &src, 0);
    glCompileShader(shader);
    GLint ok = 0;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    CHECK(ok);
    return shader;
}

#ifdef OMX_GLES
#include "stock_video.h"
#else
static void draw(GLuint program, int phase)
{
    GLint swap = glGetUniformLocation(program, "phase");
    CHECK(swap >= 0);
    glUniform1f(swap, phase);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glReadPixels(0, 0, WIDTH, HEIGHT, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    CHECK(glGetError() == GL_NO_ERROR);
    for (int y = 0; y < HEIGHT; ++y) {
        for (int x = 0; x < WIDTH; ++x) {
            unsigned char *p = pixels[y][x];
            CHECK(p[0] == 255 * ((x >= WIDTH / 2) ^ phase));
            CHECK(p[1] == 255 * (y >= HEIGHT / 2));
            CHECK(p[2] == 255 * phase && p[3] == 255);
        }
    }
}

#endif

#ifdef OMX_GLES
void render_video(const uint8_t *frame, int planar)
#else
void _start(void)
#endif
{
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    CHECK(display != EGL_NO_DISPLAY && eglInitialize(display, 0, 0));
    const EGLint request[] = {
        EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE
    };
    EGLConfig config;
    EGLint count = 0;
    CHECK(eglChooseConfig(display, request, &config, 1, &count) && count == 1);
    const EGLint size[] = {EGL_WIDTH, WIDTH, EGL_HEIGHT, HEIGHT, EGL_NONE};
    EGLSurface target = eglCreatePbufferSurface(display, config, size);
    CHECK(target != EGL_NO_SURFACE);
    const EGLint attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext ctx = eglCreateContext(display, config, EGL_NO_CONTEXT, attrs);
    CHECK(ctx != EGL_NO_CONTEXT && eglMakeCurrent(display, target, target, ctx));
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    CHECK(renderer && !strcmp(renderer, "Mali-400 MP"));
#ifdef OMX_GLES
    GLuint vs = compile(GL_VERTEX_SHADER, video_vertex);
    GLuint fs = compile(GL_FRAGMENT_SHADER, video_fragment);
#else
    GLuint vs = compile(GL_VERTEX_SHADER,
        "attribute vec2 p; void main(){ gl_Position=vec4(p,0.,1.); }");
    GLuint fs = compile(GL_FRAGMENT_SHADER,
        "precision mediump float; uniform float phase;"
        "void main(){ vec2 q=step(vec2(512.,300.),gl_FragCoord.xy);"
        "gl_FragColor=vec4(abs(q.x-phase),q.y,phase,1.); }");
#endif
    GLuint program = glCreateProgram();
    CHECK(program);
    glAttachShader(program, vs);
    glAttachShader(program, fs);
    glBindAttribLocation(program, 0, "p");
    glLinkProgram(program);
    GLint ok = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    CHECK(ok);
    glUseProgram(program);
    glDisable(GL_DITHER);
    glViewport(0, 0, WIDTH, HEIGHT);
    const GLfloat quad[] = {-1,-1, 1,-1, -1,1, 1,1};
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, quad);
    glEnableVertexAttribArray(0);
#ifdef OMX_GLES
    draw_video(program, frame, planar);
#else
    draw(program, 0);
    draw(program, 1);
#endif
    glDeleteProgram(program);
    glDeleteShader(vs);
    glDeleteShader(fs);
    CHECK(glGetError() == GL_NO_ERROR);
    CHECK(eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
    CHECK(eglDestroyContext(display, ctx) && eglDestroySurface(display, target));
    CHECK(eglTerminate(display));
#ifdef OMX_GLES
    REPORT("PASS Mali-400 MP GLES2 decoded 640x480 to 800x600 with side bars, 614400 pixels verified");
#else
    REPORT("PASS Mali-400 MP GLES2 two 1024x600 RGBA frames read back");
    _exit(0);
#endif
}
