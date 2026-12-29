"""Run Android 17 lockscreen icon initialization with counting Kotlin stand-ins."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

SOURCE = "packages/SystemUI/src/com/android/systemui/keyguard/ui/view/DeviceEntryIconView.kt"
HARNESS = """
object android { object app { object ActivityManager {
    var low = false
    fun isLowRamDeviceStatic() = low
} } }
object R {
    object drawable { DRAWABLES }
    object id { IDS }
}
class AnimatedVectorDrawable
class Entry {
    val context = this
    val animatedIconDrawable = this
    val loads = mutableListOf<Int>()
    val transitions = mutableListOf<Pair<Int, Int>>()
    val calls = mutableListOf<String>()
    fun setupIconStates() { calls.add("states") }
    fun setupAccessibilityDelegate() { calls.add("accessibility") }
    fun addBgImageView() { calls.add("background") }
    fun addIconImageView() { calls.add("icon") }
    fun addTouchHandlingView() { calls.add("touch") }
    fun getDrawable(id: Int): Any {
        check(calls == listOf("states"))
        loads.add(id)
        return AnimatedVectorDrawable()
    }
    fun addTransition(from: Int, to: Int, icon: AnimatedVectorDrawable, reversible: Boolean) {
        check(!reversible)
        transitions.add(Pair(from, to))
    }
    INIT
    TRANSITIONS
}
fun main() {
    for (low in listOf(false, true, false)) {
        android.app.ActivityManager.low = low
        val view = Entry()
        check(view.calls == listOf("states", "accessibility", "background", "icon", "touch"))
        val count = if (low) 0 else 10
        check(view.loads.size == count && view.loads.distinct().size == count)
        check(view.transitions.size == count && view.transitions.distinct().size == count)
        println("PASS lowRam=$low transition loads=$count")
    }
}
"""


def check(aosp):
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86"
    compiler = aosp / "external/kotlinc/bin/kotlinc"
    with tempfile.TemporaryDirectory() as work:
        source = Path(work) / SOURCE
        source.parent.mkdir(parents=True)
        shutil.copyfile(aosp / "frameworks/base" / SOURCE, source)
        patch = Path(__file__).resolve().with_name("entry.patch")
        subprocess.run(["git", "apply", patch], cwd=work, check=True)
        code = source.read_text()
        start = code.index("    init {")
        init = code[start:code.index("    private fun setupAccessibilityDelegate", start)]
        start = code.index("    private fun setupIconTransitions")
        body = code[start:code.index("    private fun addTouchHandlingView", start)]
        fixture = HARNESS.replace("INIT", init).replace("TRANSITIONS", body)
        for group, marker in (("id", "IDS"), ("drawable", "DRAWABLES")):
            names = sorted(set(re.findall(r"R\." + group + r"\.(\w+)", body)))
            if group == "drawable":
                resources = aosp / "frameworks/base/packages/SystemUI/res-keyguard/drawable"
                paths = 0
                for name in names:
                    vector = ET.parse(resources / (name + ".xml")).getroot()
                    if vector.tag != "animated-vector" or not vector.findall(".//vector//path"):
                        raise ValueError(f"missing vector paths in {name}")
                    paths += len(vector.findall(".//vector//path"))
                print(f"Checked {len(names)} animated vector resources containing {paths} paths", flush=True)
            values = "; ".join(f"const val {key} = {i}" for i, key in enumerate(names))
            fixture = fixture.replace(marker, values)
        Path(work, "Entry.kt").write_text(fixture)
        subprocess.run([compiler, "Entry.kt", "-include-runtime", "-d", "entry.jar"],
                       env={**os.environ, "JAVA_HOME": str(jdk), "JAVA_OPTS": "-XX:ActiveProcessorCount=2"},
                       cwd=work, check=True)
        subprocess.run([jdk / "bin/java", "-jar", "entry.jar"], cwd=work, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    check(parser.parse_args().aosp.resolve())
