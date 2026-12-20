#!/usr/bin/env python3
"""Exercise the actual movie texture setup on an isolated Mesa software GLES2 context."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

PATCH = Path(__file__).with_name("bootanim-vm.patch").resolve()
FILE = Path("cmds/bootanimation/BootAnimation.cpp")
TEST = """
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <EGL/egl.h>
#include <GLES2/gl2.h>
int main(void) {
    EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    assert(eglInitialize(d, NULL, NULL));
    EGLConfig config;
    EGLint count;
    const EGLint attr[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                           EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_NONE};
    assert(eglChooseConfig(d, attr, &config, 1, &count) && count == 1);
    const EGLint pbuffer[] = {EGL_WIDTH, 8, EGL_HEIGHT, 8, EGL_NONE};
    EGLSurface s = eglCreatePbufferSurface(d, config, pbuffer);
    const EGLint version[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext c = eglCreateContext(d, config, EGL_NO_CONTEXT, version);
    assert(eglMakeCurrent(d, s, s, c));
    printf("Driver: %s (%s)\\n", glGetString(GL_VERSION), glGetString(GL_RENDERER));
    assert(strstr((const char*) glGetString(GL_VERSION), "OpenGL ES 2.0 Mesa"));
    assert(strstr((const char*) glGetString(GL_RENDERER), "softpipe"));
    assert(glGetError() == GL_NO_ERROR);
    @BEFORE@
    assert(glGetError() == GL_INVALID_ENUM && glGetError() == GL_NO_ERROR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    assert(glGetError() == GL_NO_ERROR);
    @AFTER@
    assert(glGetError() == GL_NO_ERROR);
    GLint value;
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, &value);
    assert(value == GL_LINEAR && glGetError() == GL_NO_ERROR);
    assert(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
    assert(eglDestroyContext(d, c) && eglDestroySurface(d, s) && eglTerminate(d));
    puts("movie(): GL_INVALID_ENUM before, GL_NO_ERROR after, GL_LINEAR preserved");
    return 0;
}
"""


def setup(text):
    if "EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE" not in text:
        raise ValueError("review context version")
    pos = text.index("bool BootAnimation::movie()")
    start = text.index("    glBlendFunc(", pos)
    return text[start:text.index("    bool clockFontInitialized", start)]


def check(base, tmp):
    target = tmp / FILE
    target.parent.mkdir(parents=True)
    shutil.copyfile(base / FILE, target)
    before = target.read_text()
    subprocess.run(["git", "apply", "--unidiff-zero", PATCH], cwd=tmp, check=True)
    after = target.read_text()
    bad = "    glEnable(GL_TEXTURE_2D);\n"
    if before.count(bad) != 1 or after != before.replace(bad, ""):
        raise ValueError("unexpected BootAnimation source or patch")
    source = TEST.replace("@BEFORE@", setup(before)).replace("@AFTER@", setup(after))
    (tmp / "probe.c").write_text(source)
    mesa = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")
    if not mesa.is_file():
        raise SystemExit("Install the Mesa EGL vendor and GLES2 development packages")
    env = dict(os.environ, __EGL_VENDOR_LIBRARY_FILENAMES=str(mesa),
               EGL_PLATFORM="surfaceless", LIBGL_ALWAYS_SOFTWARE="1",
               GALLIUM_DRIVER="softpipe", MESA_GLES_VERSION_OVERRIDE="2.0",
               MESA_SHADER_CACHE_DISABLE="true", TMPDIR=str(tmp))
    subprocess.run(["cc", "-Wall", "-Werror", "probe.c", "-o", "probe", "-lEGL", "-lGLESv2"],
                   env=env, cwd=tmp, check=True)
    subprocess.run(["./probe"], env=env, cwd=tmp, timeout=30, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as work:
        check(parser.parse_args().aosp / "frameworks/base", Path(work))
