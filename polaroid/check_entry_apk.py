"""Check the optimized Android 17 lockscreen constructor and optional shared Shell resource."""
import argparse
from pathlib import Path
import re
import subprocess

from check_stock import require


def constructor(lines):
    """Stream dexdump output, retaining only the expected constructor."""
    target = b"Lcom/android/systemui/keyguard/ui/view/DeviceEntryIconView;"
    selected = active = False
    count = 0
    code = []
    for line in lines:
        if line.startswith(b"  Class descriptor"):
            selected = line.split(b":", 1)[-1].strip() == b"'" + target + b"'"
            active = False
        elif selected and line.startswith(b"      name "):
            active = line.split(b":", 1)[-1].strip() == b"'<init>'"
            count += int(active)
        elif active and b"|" in line:
            insn = re.match(rb"([0-9a-f]+): (.*)", line.split(b"|", 1)[1])
            if insn:
                code.append((int(insn[1], 16), insn[2].split(b" //")[0]))
    require(count == 1 and code and code[0][0] == 0 and
            all(a[0] < b[0] for a, b in zip(code, code[1:])), "ambiguous lockscreen constructor")
    gates = [i for i, (_, op) in enumerate(code)
             if op == b"invoke-static {}, Landroid/app/ActivityManager;.isLowRamDeviceStatic:()Z"]
    require(len(gates) == 1 and gates[0] + 2 < len(code), "missing low RAM guard")
    index = gates[0]
    result = re.fullmatch(rb"move-result (v\d+)", code[index + 1][1])
    branch = re.fullmatch(rb"if-nez (v\d+), ([0-9a-f]+)", code[index + 2][1])
    require(result and branch and result[1] == branch[1], "wrong low RAM branch")
    after = next((i for i, (pc, _) in enumerate(code) if pc == int(branch[2], 16)), -1)
    delegate = target[:-1] + b"$setupAccessibilityDelegate$1;"
    require(index + 2 < after < len(code) - 2 and code[after][1].startswith(b"new-instance ")
            and code[after][1].endswith(delegate) and delegate + b".<init>:" in code[after + 1][1]
            and b";.setAccessibilityDelegate:" in code[after + 2][1],
            "low RAM branch must land on accessibility setup")
    state = b"AnimatedStateListDrawable;.addState:"
    transition = b"AnimatedStateListDrawable;.addTransition:"
    load = b"Context;.getDrawable:"
    calls = [(i, name) for i, (_, op) in enumerate(code) for name in (state, transition, load) if name in op]
    require(sum(name == state and i < index for i, name in calls) == 7 and
            [name for i, name in calls if index < i < after] == [load, transition] * 10 and
            all(index < i < after for i, name in calls if name == transition) and
            not any(i >= after and name == state for i, name in calls), "unexpected lockscreen state or transition calls")


def shared_shell(resources):
    values = re.findall(rb"^ +resource 0x[0-9a-f]+ bool/config_enableShellMainThread\n((?: +\([^\n]*\n)+)",
                        resources, re.M)
    require(len(values) == 1 and values[0].strip() == b"() false", "expected shared Shell thread")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("dexdump", type=Path)
    parser.add_argument("--shared-shell", type=Path, metavar="AAPT2")
    args = parser.parse_args()
    with subprocess.Popen([args.dexdump, "-d", args.apk], stdout=subprocess.PIPE) as proc:
        constructor(proc.stdout)
        require(proc.wait() == 0, "dexdump failed")
    print("Verified seven states and a low RAM branch over ten icon transitions")
    if args.shared_shell:
        shared_shell(subprocess.check_output([args.shared_shell, "dump", "resources", args.apk]))
        print("Verified shared WM Shell resource")
