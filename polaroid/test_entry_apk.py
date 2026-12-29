"""Reject partial lockscreen optimizations in the VM SystemUI package."""
import unittest
from check_entry_apk import constructor, shared_shell


class EntryTest(unittest.TestCase):
    def test_branch(self):
        target = b"Lcom/android/systemui/keyguard/ui/view/DeviceEntryIconView;"
        delegate = target[:-1] + b"$setupAccessibilityDelegate$1;"
        header = [b"  Class descriptor  : '" + target + b"'", b"      name  : '<init>'"]
        ops = ([b"invoke-virtual {}, AnimatedStateListDrawable;.addState:"] * 7 +
               [b"invoke-static {}, Landroid/app/ActivityManager;.isLowRamDeviceStatic:()Z",
                b"move-result v2", b"if-nez v2, 001e"] +
               [b"invoke-virtual {}, Context;.getDrawable:",
                b"invoke-virtual {}, AnimatedStateListDrawable;.addTransition:"] * 10 +
               [b"new-instance v1, " + delegate, b"invoke-direct {}, " + delegate + b".<init>:",
                b"invoke-virtual {}, FrameLayout;.setAccessibilityDelegate:"])
        rows = header + [b"|%04x: " % index + op for index, op in enumerate(ops)]
        constructor(rows)
        for before, after in ((b"setAccessibilityDelegate", b"unrelated"),
                              (b"if-nez", b"if-eqz"), (b"001e", b"001d"), (b"move-result v2", b"move-result v3"),
                              (b"addState", b"addTransition"), (b"getDrawable", b"getColor"),
                              (b"DeviceEntryIconView;", b"Other;"), (b"setupAccessibilityDelegate", b"other")):
            with self.assertRaises(ValueError):
                constructor([row.replace(before, after) for row in rows])
        with self.assertRaises(ValueError):
            constructor(rows * 2)

    def test_shell_resource(self):
        value = b"    resource 0x7f050028 bool/config_enableShellMainThread\n      () false\n"
        shared_shell(value)
        for bad in (b"", value + value, value.replace(b"false", b"true"), value + b"      (land) true\n"):
            with self.assertRaises(ValueError):
                shared_shell(bad)
