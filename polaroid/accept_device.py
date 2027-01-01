"""Read-only USB checks for the MIDB147PCE51.112 port. No raw device logs."""
import argparse
import re
import subprocess
import sys

import accept_apps
import accept_audio
import accept_camera
import accept_display
import accept_keys
import accept_power
import accept_radio
import accept_sensor
import accept_storage


def adb_output(adb, *args):
    try:
        proc = subprocess.run([adb, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=25, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode:
        return None
    return proc.stdout.decode("utf-8", errors="replace").strip("\r\n")


def usb_transport(listing):
    # Pin a transport ID across the entire run. Never select by serial or
    # fall through to a network transport if the cable is disconnected.
    usb = [line.split() for line in (listing or "").splitlines()
           if any(part.startswith("usb:") for part in line.split()[2:])]
    if len(usb) != 1 or usb[0][1] != "device":
        return None
    ids = [part.split(":")[1] for part in usb[0][2:] if re.fullmatch(r"transport_id:[1-9][0-9]*", part)]
    return ids[0] if len(ids) == 1 else None


def inspect(run, *, public_sd=False):
    result = {}
    for key, command, expected in (
        ("board_model", "getprop ro.product.model", "MIDB147PCE51.112"),
        ("board_product", "getprop ro.product.device", "mid4x10"),
        ("board_abi", "getprop ro.product.cpu.abi", "armeabi-v7a"),
        ("board_android17", "getprop ro.build.version.release", "17"),
        ("board_api37", "getprop ro.build.version.sdk", "37"),
        ("board_boot_completed", "getprop sys.boot_completed", "1"),
    ):
        result[key] = (run(command) or "").strip() == expected
        if not result[key]:
            return result
    result["board_selinux"] = (run("getenforce") or "").strip() == "Enforcing"
    result["board_adb_auth"] = (run("getprop ro.adb.secure") or "").strip() == "1"
    for module in (accept_display, accept_radio, accept_apps, accept_audio, accept_camera,
                   accept_power, accept_sensor, accept_storage, accept_keys):
        result.update(module.check(run))
    if public_sd:
        result["storage_public_sd_mounted"] = accept_storage.public_sd(run(accept_storage.SD_MOUNT))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb", help="path to the host adb executable")
    parser.add_argument("--public-sd", action="store_true",
                        help="also require a mounted public card on the RK3126 microSD controller")
    args = parser.parse_args()
    transport = usb_transport(adb_output(args.adb, "devices", "-l"))
    if not transport:
        print("Need exactly one authorized USB transport", file=sys.stderr)
        return 2

    def run(command):
        return adb_output(args.adb, "-t", transport, "shell", command)

    results = inspect(run, public_sd=args.public_sd)
    for name, passed in results.items():
        print("PASS" if passed else "UNCONFIRMED", name)
    if not results.get("board_boot_completed"):
        print("Stopped before feature checks. Target or completed boot not confirmed.")
        return 2
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
