"""Read-only ALSA checks for the card selected by Mid4x10Playback.h."""
import re


def check(run) -> dict[str, bool]:
    card = run("grep -E '^ *0 .* - MID4X10$' /proc/asound/cards") or ""
    pcm = run("grep '^00-00:' /proc/asound/pcm") or ""
    selected = bool(re.fullmatch(r" *0 \[[^\]]+\]: .* - MID4X10", card))
    rows = pcm.splitlines()
    fields = rows[0].split(" : ")[2:] if len(rows) == 1 and rows[0].startswith("00-00: ") else []
    return {f"audio_{direction}_pcm": selected and any(
        re.fullmatch(direction + r" [1-9][0-9]*", field) for field in fields)
        for direction in ("playback", "capture")}
