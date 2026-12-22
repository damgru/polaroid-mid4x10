"""Bind a private SD probe ramdisk to its boot partition before Android mounts anything."""
import json
from pathlib import Path
import subprocess
import tempfile
from uuid import UUID

from check_stock import require
from ram import secure_guest

SOURCE = Path(__file__).parent / "ram/sd_guard.c"
PROBE = b"MID4X10: checking live SD partitions"
ACCEPT = b"MID4X10: SD guard accepted"
REJECT = b"MID4X10: SD guard rejected"


def partition_table(card):
    require(card.is_file() and not card.is_symlink(), "expected a regular SD image")
    table = json.loads(subprocess.check_output(["sfdisk", "--json", card]))["partitiontable"]
    parts = table["partitions"]
    require(table["label"] == "gpt" and table["sectorsize"] == 512 and
            [p["name"] for p in parts] == ["boot", "system", "mid4x10-data", "mid4x10-meta"],
            "unexpected guarded SD layout")
    return parts


def geometry(card):
    # make_card has checked this generated image against the requested layout.
    return tuple(p[key] for p in partition_table(card) for key in ("start", "size"))


def geometry_flags(extents):
    if extents is None:
        return []  # Standalone UUID parser tests without a generated card.
    require(len(extents) == 8 and all(type(n) is int and 0 < n < 2**32 for n in extents),
            "invalid SD sector counts")
    end = 0
    for start, size in zip(extents[::2], extents[1::2]):
        require(end <= start and start + size <= 2**32, "invalid SD sector range")
        end = start + size
    return ["-DSD_GEOMETRY={" + ",".join(f'"{n}"' for n in extents) + "}"]


def guard_layout(card):
    parts = partition_table(card)
    return dict(sd_extents=tuple(p[k] for p in parts for k in ("start", "size")),
                sd_uuids=tuple(str(UUID(p["uuid"])) for p in parts))


def uuid_flags(uid, uuids):
    if uuids is None:
        return []  # Older standalone guard callers only supplied the boot UUID.
    require(isinstance(uuids, (tuple, list)) and len(uuids) == 4 and all(isinstance(v, str) for v in uuids)
            and uuids[0] == uid and len(set(uuids)) == 4,
            "expected four distinct SD partition UUIDs starting with boot")
    for value in uuids:
        parsed = UUID(value)
        require(parsed.int and str(parsed) == value, "invalid SD partition UUID")
    return ["-DSD_PART_UUIDS={" + ",".join(f'"PARTUUID={v}"' for v in uuids) + "}"]


def build(uid, *, extents=None, sectors=None, uuids=None):
    flags = geometry_flags(extents) + uuid_flags(uid, uuids)
    if sectors is not None:
        from fit_sd_image import check_sectors
        check_sectors(sectors)
        require(extents and extents[-2] + extents[-1] <= sectors - 33, "SD capacity needs fitting extents")
        flags.append(f'-DSD_SECTORS="{sectors}"')
    parsed = UUID(uid)
    require(str(parsed) == uid and parsed.int, "expected a canonical nonzero SD boot UUID")
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "init"
        subprocess.run(["clang", "--target=armv7a-linux-gnueabi", "-marm", "-mfloat-abi=soft",
                        "-ffreestanding", "-fno-stack-protector", "-fno-pie", "-nostdlib", "-static",
                        "-fuse-ld=lld", "-Wl,--build-id=none,-s,-z,max-page-size=4096",
                        "-Oz", "-Wall", "-Wextra", "-Werror", f'-DSD_BOOT_UUID="{uid}"',
                        *flags, SOURCE, "-o", binary], check=True)
        return binary.read_bytes()


def verify(log, *, accepted, wrong_uuid=False, wrong_card=False, live=False):
    medium = b"sd" if accepted or wrong_uuid or wrong_card else b"emmc"
    commands = [line.split(b"Kernel command line: ", 1)[1] for line in log.splitlines()
                if b"Kernel command line: " in line]
    require(len(commands) == 1 and [arg for arg in commands[0].split()
                                    if arg.partition(b"=")[0] == b"storagemedia"] == [b"storagemedia=" + medium],
            "missing SD guard medium evidence")
    marker, wrong = (ACCEPT, REJECT) if accepted else (REJECT, ACCEPT)
    require(log.count(marker) == 1 and wrong not in log and log.index(commands[0]) < log.index(marker),
            "unexpected SD guard result")
    if live or wrong_card:
        if accepted or wrong_card:
            require(log.count(PROBE) == 1 and log.index(commands[0]) < log.index(PROBE) < log.index(marker)
                    and b"mmcblk0: p1 p2 p3 p4" in log[:log.index(marker)], "missing live SD evidence")
        else:
            require(PROBE not in log, "invalid boot inputs reached SD probe")
    before = log.partition(marker)[0] if accepted else log
    require(not any(item in before for item in (b"init: init first stage", b"EXT4-fs (mmcblk",
                                               b"init: Loaded kernel module", b"init: Switching root")),
            "Android initialization or mount before SD guard")
    if accepted:
        require(b"init: Switching root" in log, "SD guard did not hand off to Android")


def shortened_data(card, negative):
    """Negative control retaining every partition identity and starting sector."""
    expected = partition_table(card)
    disk = negative / "short-data.raw"
    require(not disk.exists() and not disk.is_symlink(), "expected fresh negative control")
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", card, disk], check=True)
    expected[2]["size"] -= 1
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--wipe", "never",
                    "--wipe-partitions", "never", "-N", "3", disk], check=True, text=True,
                   input=f"size={expected[2]['size']}\n", stdout=subprocess.PIPE)
    actual = partition_table(disk)
    for part in expected + actual:
        part.pop("node", None)
    require(actual == expected, "geometry control changed other GPT fields")
    return disk


def changed_card(card, negative, uid, *, part=1):
    """Keep the original boot slot and all GPT fields except one partition UUID."""
    require(part in (1, 3), "expected boot or data UUID control")
    disk = negative / ("changed.raw" if part == 1 else "wrong-data-uuid.raw")
    expected = partition_table(card)
    require(UUID(expected[0]["uuid"]) == UUID(uid), "wrong source boot UUID")
    changed = UUID(int=UUID(expected[part - 1]["uuid"]).int ^ 1)
    require(changed.int and all(changed != UUID(p["uuid"]) for p in expected), "control UUID collision")
    require(not disk.exists() and not disk.is_symlink(), "expected fresh negative control")
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", card, disk], check=True)
    disk.chmod(0o600)
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--part-uuid", disk, str(part),
                    str(changed)], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["sfdisk", "--verify", disk], check=True, capture_output=True)
    require(partition_table(card) == expected, "source GPT changed")
    expected[part - 1]["uuid"] = str(changed)
    actual = partition_table(disk)
    for entry in expected + actual:
        entry.pop("node", None)
        entry["uuid"] = str(UUID(entry["uuid"]))
    require(actual == expected, "UUID control changed other GPT fields")
    disk.chmod(0o400)
    return disk


def check_rejection(tmp, work, build_dir, card, path, blob, *, dual=False, quad=False, loader_regs=None, trust_nomap=False, dw_qemu=None, lvds=False):
    from sd_boot import mismatched_card

    # Change one input per negative control. QEMU uses disposable overlays.
    original = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True).strip()
    require(original.split().count("storagemedia=sd") == 1, "expected SD arguments")
    swapped, uid = mismatched_card(blob)
    require(len(swapped) == len(blob), "changed initramfs bounds")
    cases = ["wrong-medium", "wrong-uuid", "wrong-card"]
    if loader_regs is not None:
        cases.append("short-data")
    for case in cases:
        wrong_uuid = case == "wrong-uuid"
        negative = tmp / case
        negative.mkdir()
        tree = negative / "negative.dtb"
        tree.write_bytes(path.read_bytes())
        args = original
        disk = card
        if case == "wrong-card":
            disk = changed_card(card, negative, uid)
        if case == "short-data":
            disk = shortened_data(card, negative)
        if case == "wrong-medium":
            args = original.replace("storagemedia=sd", "storagemedia=emmc")
            subprocess.run(["fdtput", "-ts", tree, "/chosen", "bootargs", args], check=True)
        ram = negative / "ram.gz"
        ram.write_bytes(swapped if wrong_uuid else blob)
        log, _ = secure_guest.boot(negative, work, build_dir / "arch/arm/boot/zImage", ram, args,
                                   card=disk, timeout=60, rng=True, split_monitor=True, dual=dual, quad=quad,
                                   relocated_tree=tree.read_bytes(), loader_regs=loader_regs, trust_nomap=trust_nomap, dw_qemu=dw_qemu, lvds=lvds,
                                   stop=lambda data: REJECT in data or ACCEPT in data or b"Kernel panic" in data)
        verify(log, accepted=False, wrong_uuid=wrong_uuid, wrong_card=case in ("wrong-card", "short-data"), live=True)
    print("PASS SD guard rejected separately:", ", ".join(cases))
