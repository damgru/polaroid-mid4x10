"""Read-only checks for shared storage, without listing user files."""
import re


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


# Keep labels, GUIDs and unrelated device paths on the device. Match the RK3126
# removable controller, independently of the order of MMC host registration.
SD_ROWS = r"""sed -n -E '
/^ *DiskInfo\{disk:179,[0-9]+\}: *$/ {
    p
    n
    s/^ *flags=([A-Z_|]+) size=[1-9][0-9]* label=.*$/flags=\1/p
    n
    /^ *sysPath=\/sys\/+devices\/platform\/10214000\.mmc\/mmc_host\/mmc[0-9]+\/mmc[0-9]+:[0-9a-f]{4}\/block\/mmcblk[0-9]+ *$/p
}
/^ *VolumeInfo\{public:179,[0-9]+\}: *$/ {
    p
    n
    s/^ *type=PUBLIC diskId=(disk:179,[0-9]+) partGuid=[^ ]* mountFlags=([A-Z_|]+) mountUserId=([0-9]+) state=([A-Z_]+) *$/\1 \2 \3 \4/p
}'"""
SD_MOUNT = "dumpsys -t 10 mount | " + SD_ROWS


def public_sd(output):
    """Match one Android public volume to its own removable DiskInfo record."""
    rows = [line.strip() for line in (output or "").splitlines()]
    disks = {}
    volumes = {}
    for i, row in enumerate(rows):
        disk = re.fullmatch(r"DiskInfo\{(disk:179,[0-9]+)\}:", row)
        volume = re.fullmatch(r"VolumeInfo\{(public:179,[0-9]+)\}:", row)
        if disk:
            if disk[1] in disks:
                return False
            disks[disk[1]] = rows[i + 1:i + 3]
        elif volume:
            if volume[1] in volumes:
                return False
            volumes[volume[1]] = rows[i + 1:i + 2]
    slots = []
    for key, fields in disks.items():
        if len(fields) != 2 or not fields[0].startswith("flags="):
            continue
        flags = fields[0][6:].split("|")
        if "SD" not in flags or "USB" in flags:
            continue
        if re.fullmatch(r"sysPath=/sys/+devices/platform/10214000\.mmc/mmc_host/(mmc[0-9]+)/"
                        r"\1:[0-9a-f]{4}/block/mmcblk[0-9]+", fields[1]):
            slots.append(key)
    if len(slots) != 1:
        return False
    matches = [fields[0].split() for fields in volumes.values()
               if fields and fields[0].startswith(slots[0] + " ")]
    return (len(matches) == 1 and len(matches[0]) == 4 and matches[0][2:] == ["0", "MOUNTED"]
            and "VISIBLE_FOR_WRITE" in matches[0][1].split("|"))
