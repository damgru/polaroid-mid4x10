"""Check ARM32 input capabilities without collecting keystrokes or device identifiers."""
import re


INPUT = """grep -E '^(N: Name="(adc[-_]keys|gpio-keys)"$|P: Phys=(adc|gpio)-keys/input0$|H: Handlers=|B: KEY=|$)' /proc/bus/input/devices"""


def device(block, names, path, required):
    lines = block.splitlines()
    if [line for line in lines if line.startswith("P: ")] != [f"P: Phys={path}/input0"]:
        return None
    if sum(line.startswith("N: ") for line in lines) != 1:
        return None
    if not any(f'N: Name="{name}"' in lines for name in names):
        return None
    handlers = [line for line in lines if line.startswith("H: Handlers=")]
    masks = [line[7:] for line in lines if line.startswith("B: KEY=")]
    if len(handlers) != 1 or len(masks) != 1:
        return None
    events = re.findall(r"\bevent[0-9]+\b", handlers[0])
    if len(events) != 1 or not re.fullmatch(r"[a-f0-9]{1,8}(?: [a-f0-9]{1,8}){0,23}", masks[0]):
        return None
    words = [int(value, 16) for value in reversed(masks[0].split())]
    if all(key // 32 < len(words) and words[key // 32] & (1 << (key % 32)) for key in required):
        return events[0]
    return None


def check(run) -> dict[str, bool]:
    blocks = (run(INPUT) or "").replace("\r\n", "\n").split("\n\n")
    adc = [event for block in blocks
           if (event := device(block, ("adc-keys", "adc_keys"), "adc-keys", (114, 115, 158)))]
    power = [event for block in blocks
             if (event := device(block, ("gpio-keys",), "gpio-keys", (116,)))]
    distinct = not set(adc).intersection(power)
    return {"keys_volume_and_back": distinct and len(adc) == 1,
            "keys_power": distinct and len(power) == 1}
