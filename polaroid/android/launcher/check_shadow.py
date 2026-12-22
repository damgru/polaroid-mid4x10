"""Exercise the Android 17 icon shadow fallback with a simulated HWUI result."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


SOURCE = Path("iconloaderlib/src/com/android/launcher3/icons/GraphicsUtils.kt")
HARNESS = """
class Canvas {
    var draws = 0
    fun translate(x: Float, y: Float) = check(x == 2f && y == 2f)
    fun transformed(draw: () -> Unit) = draw()
}
class Path {
    fun resize(old: Int, new: Int): Path {
        check(old == 64 && new == 60)
        return Path()
    }
}
class ShadowGenerator(val size: Int) {
    fun addPathShadow(path: Path, canvas: Canvas) {
        check(size == 64)
        canvas.draws++
    }
}
fun interface BitmapRenderer {
    fun draw(canvas: Canvas)
    companion object {
        val hardware = Canvas()
        val software = Canvas()
        var fail = false
        fun createHardwareBitmap(w: Int, h: Int, draw: BitmapRenderer): Canvas? {
            check(w == 64 && h == 64)
            draw.draw(hardware)
            return if (fail) null else hardware
        }
        fun createSoftwareBitmap(w: Int, h: Int, draw: BitmapRenderer): Canvas {
            check(w == 64 && h == 64)
            draw.draw(software)
            return software
        }
    }
}

fun shadow(size: Int = 64, shapePath: Path = Path()): Canvas {
    val offset = 2
    SHADOW_BODY
    return shadowLayer
}

fun main() {
    with(BitmapRenderer) {
        check(shadow() === hardware && hardware.draws == 1 && software.draws == 0)
        fail = true
        check(shadow() === software && hardware.draws == 2 && software.draws == 1)
        fail = false
        check(shadow() === hardware && hardware.draws == 3 && software.draws == 1)
    }
}
"""


def check(aosp):
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86"
    compiler = aosp / "external/kotlinc/bin/kotlinc"
    patch = Path(__file__).resolve().with_name("icon-shadow.patch")
    with tempfile.TemporaryDirectory() as work:
        source = Path(work) / SOURCE
        source.parent.mkdir(parents=True)
        shutil.copyfile(aosp / "frameworks/libs/systemui" / SOURCE, source)
        subprocess.run(["git", "apply", patch], cwd=work, check=True)
        code = source.read_text()
        start = code.index("val drawShadow =", code.index("fun generateIconShape("))
        body = code[start:code.index("val roundRectEstimation =", start)]
        Path(work, "Shadow.kt").write_text(HARNESS.replace("SHADOW_BODY", body))
        subprocess.run([compiler, "Shadow.kt", "-include-runtime", "-d", "shadow.jar"],
                       env={**os.environ, "JAVA_HOME": str(jdk)}, check=True, cwd=work)
        subprocess.run([jdk / "bin/java", "-jar", "shadow.jar"], check=True, cwd=work)
        print("PASS icon shadow hardware, missing frame and hardware recovery")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    check(parser.parse_args().aosp.resolve())
