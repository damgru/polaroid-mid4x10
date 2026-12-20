"""Read-only checks for primary shared storage, without listing user files."""


MOUNT = "dumpsys -t 10 mount | grep -A1 '^ *VolumeInfo{emulated;0}:$'"
DIRECTORY = "stat -c %F /storage/emulated/0"
FILESYSTEM = "stat -f -c %t /storage/emulated/0"


def mounted(output):
    lines = (output or "").splitlines()
    if len(lines) != 2 or lines[0].strip() != "VolumeInfo{emulated;0}:":
        return False
    fields = {}
    for pair in lines[1].split():
        key, sep, value = pair.partition("=")
        if not sep or key in fields:
            return False
        fields[key] = value
    flags = fields.get("mountFlags", "").split("|")
    return (fields.get("type") == "EMULATED" and fields.get("mountUserId") == "0"
            and fields.get("state") == "MOUNTED" and "PRIMARY" in flags
            and "VISIBLE_FOR_WRITE" in flags)


def check(run) -> dict[str, bool]:
    return {
        "storage_primary_mounted": mounted(run(MOUNT)),
        "storage_primary_directory": run(DIRECTORY) == "directory",
        "storage_primary_fuse": run(FILESYSTEM) == "65735546",
    }
