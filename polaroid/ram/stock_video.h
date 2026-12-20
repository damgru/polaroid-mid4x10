// Fixed 640x480 Hantro fixture. ES2 texture uploads, no native buffer sharing.
static const char video_vertex[] =
    "attribute vec2 p; varying mediump vec2 uv;"
    "void main(){ gl_Position=vec4(p,0.,1.); uv=vec2(0.5)+p*vec2(0.5,-0.5); }";
static const char video_fragment[] =
    "precision mediump float; varying mediump vec2 uv;"
    "uniform sampler2D luma,cb,cr;"
    "void main(){"
    "float y=(texture2D(luma,uv).r-16./255.)*1.164;"
    "float u=texture2D(cb,uv).r-128./255.;"
    "float v=texture2D(cr,uv).r-128./255.;"
    "gl_FragColor=vec4(y+1.596*v,y-0.392*u-0.813*v,y+2.017*u,1.); }";

static void upload(GLuint program, GLuint id, int unit, const char *name,
                   int width, int height, const uint8_t *bytes)
{
    GLint sampler = glGetUniformLocation(program, name);
    CHECK(sampler >= 0);
    glUniform1i(sampler, unit);
    glActiveTexture(GL_TEXTURE0 + unit);
    glBindTexture(GL_TEXTURE_2D, id);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_LUMINANCE, width, height, 0,
                 GL_LUMINANCE, GL_UNSIGNED_BYTE, bytes);
    CHECK(glGetError() == GL_NO_ERROR);
}

static int matches(int actual, int scaled)
{
    int expected = (scaled + 128) >> 8;
    expected = expected < 0 ? 0 : expected > 255 ? 255 : expected;
    return actual >= expected - 2 && actual <= expected + 2;
}

static void draw_video(GLuint program, const uint8_t *frame, int planar)
{
    enum { CHROMA = 320 * 240, LEFT = 112 };
    static uint8_t u[CHROMA], v[CHROMA];
    const uint8_t *uv = frame + 640 * 480;
    for (unsigned i = 0; i < CHROMA; ++i) {
        u[i] = uv[planar ? i : 2 * i];
        v[i] = uv[planar ? CHROMA + i : 2 * i + 1];
    }
    GLuint ids[3];
    glGenTextures(3, ids);
    upload(program, ids[0], 0, "luma", 640, 480, frame);
    upload(program, ids[1], 1, "cb", 320, 240, u);
    upload(program, ids[2], 2, "cr", 320, 240, v);
    glClearColor(0, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glViewport(LEFT, 0, 800, HEIGHT);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glReadPixels(0, 0, WIDTH, HEIGHT, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    glDeleteTextures(3, ids);
    CHECK(glGetError() == GL_NO_ERROR);
    // Each 16x16 source tile covers 20x20 output pixels. Readback starts at the bottom.
    for (int row = 0; row < HEIGHT; ++row) {
        for (int x = 0; x < WIDTH; ++x) {
            const uint8_t *p = pixels[row][x];
            CHECK(p[3] == 255);
            if (x < LEFT || x >= WIDTH - LEFT) {
                CHECK(!p[0] && !p[1] && !p[2]);
                continue;
            }
            int y = 298 * (((HEIGHT - 1 - row) / 20 * 7 + (x - LEFT) / 20 * 3) % 200);
            CHECK(matches(p[0], y + 409 * 32));
            CHECK(matches(p[1], y + 100 * 48 - 208 * 32));
            CHECK(matches(p[2], y - 516 * 48));
        }
    }
}
