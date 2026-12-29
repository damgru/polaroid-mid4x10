"""Run Launcher3's patched XML ownership paths against strict lazy parsers."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PATCH = Path(__file__).resolve().parent / "android/launcher/layout-xml.patch"


def block(source, signature, indent, after=""):
    start = source.index(signature, source.index(after))
    end = source.index("\n" + " " * indent + "}", start)
    return source[start:end + indent + 2]


@unittest.skipUnless(os.getenv("AOSP"), "requires Android 17 Launcher3 sources")
class LayoutTest(unittest.TestCase):
    def test_parser_lifetime(self):
        launcher = Path(os.environ["AOSP"]) / "packages/apps/Launcher3"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            rel = Path("src/com/android/launcher3")
            (root / rel).mkdir(parents=True)
            for name in ("AutoInstallsLayout.java", "DefaultLayoutParser.java"):
                (root / rel / name).write_bytes((launcher / rel / name).read_bytes())
            subprocess.run(["git", "apply", PATCH], cwd=root, check=True)
            auto = (root / rel / "AutoInstallsLayout.java").read_text()
            folders = (root / rel / "DefaultLayoutParser.java").read_text()
            methods = [
                block(auto, "public AutoInstallsLayout(", 4),
                block(auto, "public int loadLayout(", 4),
                block(auto, "private int parseResourceLayout(", 4),
                block(folders, "class PartnerFolderParser ", 4),
                block(folders, "class MyFolderParser ", 4),
            ]
            self.assertIn("return parseResourceLayout(resId, null);", auto)
            source = root / "AutoInstallsLayout.java"
            source.write_text(HARNESS + "\n".join(methods) + TRIAL)
            subprocess.run(["javac", "-d", root, source], check=True)
            subprocess.run(["java", "-ea", "-cp", root, "AutoInstallsLayout"], check=True, timeout=15)


HARNESS = r"""
import java.io.IOException;
import java.util.concurrent.Callable;
class AutoInstallsLayout {
    static class Context {}
    static class LauncherWidgetHolder {}
    static class LayoutParserCallback {}
    static class SQLiteDatabase {}
    static class XmlPullParserException extends Exception {}
    static class Log { static void e(String tag, String message, Exception error) {} }
    static String TAG = "layout", TAG_FOLDER = "folder", ATTR_FOLDER_ITEMS = "items";
    static String RES_PARTNER_FOLDER = "partner";
    static int opened, closed, fail;
    static class XmlResourceParser implements AutoCloseable {
        final int id;
        boolean done;
        XmlResourceParser(int id) { this.id = id; opened++; }
        public void close() { assert !done; done = true; closed++; }
    }
    static class XmlElement {
        XmlResourceParser parser;
        int id;
        int getResource(String name, int fallback) { return id; }
    }
    static XmlElement getRootElement(XmlResourceParser p, String tag) throws IOException {
        assert !p.done;
        if (p.id == fail) throw new IOException();
        assert p.id == 1 ? "root".equals(tag) : p.id == 2 ? tag == null : "folder".equals(tag);
        XmlElement item = new XmlElement();
        item.parser = p;
        return item;
    }
    static class SourceResources {
        static SourceResources wrap(Resources r) { return r; }
        XmlResourceParser getXml(int id) { return new XmlResourceParser(id); }
    }
    static class Resources extends SourceResources {}
    static class Partner {
        static Partner get(Object pm) { return new Partner(); }
        int getXmlResId(String key) { return 3; }
        Resources getResources() { return new Resources(); }
    }
    interface TagParser {
        int parseAndAdd(XmlElement e) throws XmlPullParserException, IOException;
    }
    Object getFolderElementsMap() { return null; }
    class FolderParser implements TagParser {
        FolderParser(Object... items) {}
        public int parseAndAdd(XmlElement e) throws XmlPullParserException, IOException {
            assert !e.parser.done;
            if (fail == -1) throw new IOException();
            return e.parser.id;
        }
    }
    SQLiteDatabase mDb;
    Object mPackageManager;
    SourceResources mSourceRes;
    int mLayoutResource;
    String mLayoutRootTag;
    Callable<XmlElement> mInitialLayoutSupplier;
    AutoInstallsLayout(Context c, LauncherWidgetHolder h, LayoutParserCallback cb,
                       SourceResources resources, Callable<XmlElement> supplier) {
        mSourceRes = resources;
        mInitialLayoutSupplier = supplier;
    }
    int parseLayout(XmlElement e) throws XmlPullParserException, IOException {
        assert !e.parser.done;
        if (e.parser.id == 1) {
            int nested = parseResourceLayout(2, null);
            assert !e.parser.done && nested == 2;
        }
        if (fail == -1) throw new IOException();
        return e.parser.id;
    }
"""
TRIAL = r"""
    public static void main(String[] args) throws Exception {
        Resources res = new Resources();
        AutoInstallsLayout l = new AutoInstallsLayout(null, null, null, res, 1, "root");
        for (int fault : new int[]{0, 1, 2, -1, 0}) {
            fail = fault;
            int before = opened;
            assert l.loadLayout(null) == (fault == 0 ? 1 : -1);
            assert opened == before + (fault == 1 ? 1 : 2) && opened == closed;
        }
        XmlElement caller = new XmlElement();
        caller.parser = res.getXml(5);
        fail = 0;
        assert new AutoInstallsLayout(null, null, null, res, () -> caller).loadLayout(null) == 5;
        assert l.new MyFolderParser().parseAndAdd(caller) == 5;
        caller.id = 4;
        for (int id : new int[]{3, 4}) {
            TagParser folder = id == 3 ? l.new PartnerFolderParser() : l.new MyFolderParser();
            for (int fault : new int[]{0, id, -1}) {
                fail = fault;
                int before = opened;
                try {
                    int result = folder.parseAndAdd(caller);
                    assert fault == 0 && result == id;
                } catch (IOException e) { assert fault != 0; }
                assert opened == before + 1 && closed == opened - 1 && !caller.parser.done;
            }
        }
        caller.parser.close();
        assert opened == closed;
    }
}
"""
