"""Exercise the Android 17 service dispatcher's paired disconnect callbacks."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(aosp, work):
    here = Path(__file__).resolve().parent
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    base = aosp / "frameworks/base"
    rel = Path("services/core/java/com/android/server/storage/StorageUserConnection.java")
    source = work / rel
    source.parent.mkdir(parents=True)
    dispatcher = (base / "core/java/android/app/LoadedApk.java").read_text()
    start = dispatcher.index("        public void doConnected(ComponentName name, IBinder service,")
    end = dispatcher.index("\n        }", start) + len("\n        }")
    template = (here / "DisconnectTest.java.in").read_text().replace("@DISPATCH@", dispatcher[start:end])
    variants = {"stock": (), "bind": ("bind.patch",), "guarded": ("disconnect.patch",),
                "guarded-bind": ("bind.patch", "disconnect.patch")}
    for variant, patches in variants.items():
        shutil.copyfile(base / rel, source)
        for patch in patches:
            subprocess.run(["git", "apply", "--whitespace=error", here / patch], cwd=work, check=True)
        text = source.read_text()
        start = text.index("    private final class ActiveConnection")
        stop = text.index("        private void asyncBestEffort", start)
        connect = text.index("        private CompletableFuture<IExternalStorageService> connectIfNeeded", stop)
        end = text.index("    private static final class Session", connect)
        active = text[start:stop] + text[connect:end]
        (work / "DisconnectTest.java").write_text(template.replace("@ACTIVE@", active))
        subprocess.run([jdk / "javac", "DisconnectTest.java"], cwd=work, check=True, timeout=30)
        subprocess.run([jdk / "java", "-ea", "DisconnectTest", variant], cwd=work, check=True, timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().aosp.resolve(), Path(tmp))
