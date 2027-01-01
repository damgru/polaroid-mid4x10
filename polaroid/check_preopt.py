#!/usr/bin/env python3
"""Compare two ARMv7 first-boot logcat streams for the original or WebProbe VM profile."""
import argparse
import datetime
import json
from pathlib import Path
import re
import sys

# Package -> full versioned APEX pathname. Pin identity independently of audit input.
TARGETS = {
    "android.ext.services": "/apex/com.android.extservices/priv-app/ExtServices-sminus@CP2A.260605.016/ExtServices-sminus.apk",
    "com.android.adservices.api": "/apex/com.android.adservices/priv-app/AdServicesApk@CP2A.260605.016/AdServicesApk.apk",
    "com.android.appsearch.apk": "/apex/com.android.appsearch/priv-app/com.android.appsearch.apk@CP2A.260605.016/com.android.appsearch.apk.apk",
    "com.android.bluetooth": "/apex/com.android.bt/app/Bluetooth@CP2A.260605.016/Bluetooth.apk",
    "com.android.connectivity.resources": "/apex/com.android.tethering/priv-app/ServiceConnectivityResources@CP2A.260605.016/ServiceConnectivityResources.apk",
    "com.android.devicelockcontroller": "/apex/com.android.devicelock/priv-app/DeviceLockController@CP2A.260605.016/DeviceLockController.apk",
    "com.android.federatedcompute.services": "/apex/com.android.ondevicepersonalization/app/FederatedCompute@CP2A.260605.016/FederatedCompute.apk",
    "com.android.health.connect.backuprestore": "/apex/com.android.healthfitness/app/HealthConnectBackupRestore@CP2A.260605.016/HealthConnectBackupRestore.apk",
    "com.android.healthconnect.controller": "/apex/com.android.healthfitness/priv-app/HealthConnectController@CP2A.260605.016/HealthConnectController.apk",
    "com.android.hotspot2.osulogin": "/apex/com.android.wifi/app/OsuLogin@CP2A.260605.016/OsuLogin.apk",
    "com.android.networkstack.tethering": "/apex/com.android.tethering/priv-app/TetheringNext@CP2A.260605.016/TetheringNext.apk",
    "com.android.nfc": "/apex/com.android.nfcservices/priv-app/NfcNciApex@CP2A.260605.016/NfcNciApex.apk",
    "com.android.ondevicepersonalization.services": "/apex/com.android.ondevicepersonalization/priv-app/OnDevicePersonalization@CP2A.260605.016/OnDevicePersonalization.apk",
    "com.android.permissioncontroller": "/apex/com.android.permission/priv-app/PermissionController@CP2A.260605.016/PermissionController.apk",
    "com.android.photopicker": "/apex/com.android.mediaprovider/priv-app/Photopicker@CP2A.260605.016/Photopicker.apk",
    "com.android.providers.media.module": "/apex/com.android.mediaprovider/priv-app/MediaProvider@CP2A.260605.016/MediaProvider.apk",
    "com.android.rkpdapp": "/apex/com.android.rkpd/priv-app/rkpdapp@CP2A.260605.016/rkpdapp.apk",
    "com.android.safetycenter.resources": "/apex/com.android.permission/priv-app/SafetyCenterResources@CP2A.260605.016/SafetyCenterResources.apk",
    "com.android.sdksandbox": "/apex/com.android.adservices/app/SdkSandbox@CP2A.260605.016/SdkSandbox.apk",
    "com.android.server.telecomui": "/apex/com.android.telephonycore/priv-app/TelecomUi@CP2A.260605.016/TelecomUi.apk",
    "com.android.webapp.service": "/apex/com.android.webapp/priv-app/WebAppService@CP2A.260605.016/WebAppService.apk",
    "com.android.wifi.dialog": "/apex/com.android.wifi/app/WifiDialog@CP2A.260605.016/WifiDialog.apk",
}
NO_CODE = TARGETS.pop("com.android.safetycenter.resources")
PATHS = set(TARGETS.values())
PREFIX = "/system/framework/oat/arm/"
LINE = re.compile(
    r"^(?P<ts>\d\d-\d\d \d\d:\d\d:\d\d\.\d{3,6})\s+"
    r"(?:(?P<uid>\S+)\s+)?(?P<pid>\d+)\s+\d+\s+[ID]\s+"
    r"(?P<tag>PackageManager|ArtService|artd)\s*:\s+(?P<body>.*)$"
)
RESULT = re.compile(
    r"Dexopt result: \[packageName = ([\w.]+)\] DexContainerFileDexoptResult\{"
    r"dexContainerFile=([^,]+), primaryAbi=true, abi=armeabi-v7a, "
    r"actualCompilerFilter=verify, status=(SKIPPED|PERFORMED), "
    r"dex2oatWallTimeMillis=(\d+), dex2oatCpuTimeMillis=(\d+), "
    r"sizeBytes=(\d+), sizeBeforeBytes=(\d+), extendedStatusFlags=\[([^\]]*)\]\}"
)


def encoded(path):
    return path[1:].replace("/", "@") + "@classes"


def selected(path, *, media_speed=False):
    mode = "speed" if media_speed and path == TARGETS["com.android.providers.media.module"] else "verify"
    return ("GetBestInfo: odex next to the dex file (" + PREFIX + encoded(path)
            + f".odex) is kOatUpToDate with filter '{mode}' executable 'false'")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


BRIEF = re.compile(r"^[ID]/(?P<tag>PackageManager|ArtService|artd) *\( *(?P<pid>\d+)\): (?P<body>.*)$")


TOUCH_APK = "/system/app/MidTouchProbe/MidTouchProbe.apk"
TOUCH_PACKAGE = "org.mid4x10.touchprobe"
WEB_ROOT = "/system/app/MidWebProbe"
WEB_APK = WEB_ROOT + "/MidWebProbe.apk"
LAUNCHER = "/system/system_ext/priv-app/Launcher3QuickStep"
HOME_APK = LAUNCHER + "/Launcher3QuickStep.apk"


def audit(lines, candidate, *, brief=False, touch=False, media_speed=False, web_launcher=None,
          web_preopt=False, web_reuse=False):
    """Brief serial traces supply order only. Never infer an elapsed time from them."""
    check(not web_reuse or (web_launcher == "verify" and not brief and not web_preopt),
          "full reuse requires a first-boot WebView uid log with verify Launcher3")
    check(not web_preopt or web_launcher is not None, "web preopt requires a WebView launcher profile")
    if web_launcher is not None:
        check(candidate and not touch and web_launcher in ("verify", "speed"), "invalid WebView launcher profile")
    check(not media_speed or candidate, "media speed requires prebuilt artifacts")
    check(len(PATHS) == len(TARGETS) == 21, "invalid target table")
    start = batch = last = None
    results = {}
    art_pid = None
    proof_time = {}
    other = {}
    seen = set()
    started = set()
    names = {path: name for name, path in TARGETS.items()}
    probe = None
    if touch:
        probe = TOUCH_APK
        names[probe] = TOUCH_PACKAGE
    elif web_launcher:
        probe = WEB_APK
        names[probe] = "org.mid4x10.webprobe"
        names[HOME_APK] = "com.android.launcher3"
    expected_paths = set(names)
    prebuilt = expected_paths.copy() if candidate else set()
    if probe and not web_preopt:
        prebuilt.discard(probe)
    batch_size = 98 if probe else 97
    codes = {encoded(path): path for path in PATHS}
    wall = 0
    for i, line in enumerate(lines, 1):
        m = (BRIEF if brief else LINE).fullmatch(line.rstrip("\r\n"))
        if not m:
            continue
        position = i if brief else m["ts"]
        tag, body, pid = m.group("tag", "body", "pid")
        if web_reuse and (body.startswith(("Starting boot dexopt", "Dexopting ", "Dexopt result:",
                                          "GetBestInfo:", "Running dex2oat:"))):
            check(m["uid"] == ("artd" if tag == "artd" else "1000"), "unexpected dexopt uid")
        # On the shared UART, a kernel or init message can follow a complete
        # result before logcat writes its newline. Never join split records.
        if brief and tag == "ArtService":
            body = re.sub(
                r"(?<=\})\[ *\d+\.\d{6}\] (?:read (?:descriptors|strings)|"
                r"init: Service 'exec \d+ \(/system/bin/extra_free_kbytes\.sh 7200\)' "
                r"\(pid \d+\) exited with status 0 oneshot service took \d+\.\d{6} seconds in background)$",
                "", body)
        reason = "line %d: " % i
        if tag == "PackageManager" and body.startswith("Starting boot dexopt"):
            check(start is None and body == "Starting boot dexopt for reason first-boot",
                  reason + "not a single first boot")
            start = position
            server = pid
        elif tag == "ArtService" and body.startswith("Dexopting "):
            check(start and not batch and pid == server and
                  body == f"Dexopting {batch_size} packages with reason=first-boot",
                  reason + "unexpected or repeated ART batch")
            batch = position
        elif tag == "artd" and body.startswith("GetBestInfo: "):
            if web_reuse and body.startswith("GetBestInfo: odex next to the dex file (/system/") \
                    and not body.startswith("GetBestInfo: odex next to the dex file (" + PREFIX + "apex@") \
                    and LAUNCHER + "/" not in body:
                # SKIPPED also occurs for stale boot images and incorrect loader contexts.
                row = re.fullmatch(r"GetBestInfo: odex next to the dex file "
                                   r"\((/system/[\w./-]+)/oat/arm/([\w.-]+)\.odex\)"
                                   r" is kOatUpToDate with filter '(?:verify|speed)' executable 'false'", body)
                check(row and batch and position >= batch, reason + "stale or invalid system app artifact")
                path = row[1] + "/" + row[2] + ".apk"
                art_pid = art_pid or pid
                check(art_pid == pid and path not in other and path not in results and path != probe,
                      reason + "mixed, late or duplicate system app lookup")
                other[path] = position
                continue
            if web_preopt and WEB_ROOT + "/" in body:
                target = WEB_APK
            elif probe and probe in body:
                target = probe
            elif web_launcher and LAUNCHER + "/" in body:
                target = HOME_APK
            else:
                if "apex@" not in body and "/apex/" not in body:
                    continue
                if NO_CODE in body or encoded(NO_CODE) in body:
                    continue
                target = next((p for code, p in codes.items() if code in body or p in body), None)
            if not target:
                continue
            expected = (selected(target, media_speed=media_speed) if candidate and target in PATHS else
                        "GetBestInfo: " + target + " has no usable artifacts")
            if target == HOME_APK:
                expected = (f"GetBestInfo: odex next to the dex file ({LAUNCHER}/oat/arm/Launcher3QuickStep.odex)"
                            f" is kOatUpToDate with filter '{web_launcher}' executable 'false'")
            elif target == WEB_APK and web_preopt:
                expected = (f"GetBestInfo: odex next to the dex file ({WEB_ROOT}/oat/arm/MidWebProbe.odex)"
                            " is kOatUpToDate with filter 'verify' executable 'false'")
            if brief and body.startswith(expected):
                suffix = body[len(expected):]
                if re.fullmatch(r"\[ *\d+\.\d{6}\] read (?:descriptors|strings)", suffix):
                    body = expected
            check(batch and body == expected and target not in results,
                  reason + "unexpected GetBestInfo for " + names[target])
            art_pid = art_pid or pid
            check(art_pid == pid and target not in seen and position >= batch,
                  reason + "mixed ART process, duplicate or stale GetBestInfo")
            proof_time[target] = position
            seen.add(target)
        elif tag == "artd" and body.startswith("Running dex2oat:"):
            args = body.split()
            paths = [arg.split("=", 1)[1] for arg in args if arg.startswith("--zip-location=")]
            check(len(paths) == 1 and paths[0] in seen - started
                  and paths[0] not in prebuilt
                  and paths[0] not in results and "--compiler-filter=verify" in args
                  and "--instruction-set=arm" in args and "--compilation-reason=first-boot" in args,
                  reason + "unexpected dex2oat invocation")
            check(art_pid == pid and proof_time[paths[0]] <= position,
                  reason + "mixed ART process or stale dex2oat")
            proof_time[paths[0]] = position
            started.add(paths[0])
        elif tag == "ArtService" and body.startswith("Dexopt result:"):
            row = RESULT.fullmatch(body)
            check(batch and server == pid and row, reason + "invalid ART result or boot scope")
            pkg, path, status, ms, cpu, size, before, flags = row.groups()
            check(path not in results and pkg not in results.values(), reason + "duplicate result")
            if web_reuse and path in other:
                check(other[path] <= position, reason + "late system app lookup")
            if path in expected_paths:
                check(pkg == names[path] and not flags and path in seen and proof_time[path] <= position,
                      reason + "missing matching ART evidence for " + names[path])
                if path not in prebuilt:
                    check(path in started and status == "PERFORMED" and int(ms) > 0
                          and int(size) > 0 and before == "0", reason + "missing fresh dexopt")
                    wall += int(ms)
            elif path == NO_CODE:
                check(pkg == "com.android.safetycenter.resources"
                      and flags == "EXTENDED_SKIPPED_NO_DEX_CODE", reason + "invalid resource APK")
            else:
                check(path.startswith("/system/") and not flags and pkg not in TARGETS,
                      reason + "unexpected profile")
            if path not in expected_paths or path in prebuilt:
                check(status == "SKIPPED" and ms == cpu == size == before == "0",
                      reason + "not a zero-cost SKIPPED result")
            results[path] = pkg
            last = position
    check(batch and last, "first-boot batch missing")
    check(seen == expected_paths and expected_paths <= results.keys() and NO_CODE in results
          and len(results) == batch_size, "incomplete batch: %d/%d results, %d/%d ART paths" %
          (len(results), batch_size, len(seen), len(expected_paths)))
    if web_reuse:
        check(other.keys() == results.keys() - expected_paths - {NO_CODE} and len(other) == 74,
              "missing or unrelated system app artifact")
    from_system = len(prebuilt) + len(other)
    if brief:
        return results, {"apk_performed": len(started), "apk_from_system": from_system,
                         "dex2oat_wall_sum_ms": wall, "batch_to_last_result_s": None}

    def stamp(v):
        return datetime.datetime.strptime("2000-" + v, "%Y-%m-%d %H:%M:%S.%f")
    elapsed = (stamp(last) - stamp(batch)).total_seconds()
    check(stamp(start) <= stamp(batch) and 0 <= elapsed < 86400, "invalid timestamps")
    return results, {"apk_performed": len(started), "apk_from_system": from_system,
                     "dex2oat_wall_sum_ms": wall, "batch_to_last_result_s": round(elapsed, 6)}


def stream(files):
    for path in files:
        with path.open(encoding="utf-8", errors="replace") as data:
            yield from data


def compare_web(before, after):
    """Match the two first-boot console batches even if no desktop appears."""
    control, old = audit(before, True, brief=True, web_launcher="verify")
    trial, new = audit(after, True, brief=True, web_launcher="verify", web_preopt=True)
    check(control == trial, "package lists differ")
    return {"result": "PASS", "packages": len(control), "before": old, "after": new}


def boot_batch(lines):
    """Exclude later test APK installs while rejecting mixed boots."""
    server = None
    ready = False
    for line in lines:
        row = BRIEF.fullmatch(line.rstrip("\r\n"))
        if row and ((row["tag"] == "PackageManager" and row["body"].startswith("Starting boot dexopt"))
                    or (row["tag"] == "ArtService" and row["body"].startswith("Dexopting ")
                        and "reason=first-boot" in row["body"])):
            check(not ready, "second first-boot batch")
            if row["tag"] == "PackageManager":
                server = row["pid"]
        marker = re.fullmatch(r"I/boot_progress_ams_ready *\( *(\d+)\): [1-9]\d*", line.rstrip("\r\n"))
        if marker:
            check(not ready and marker[1] == server, "unexpected AMS ready marker")
            ready = True
        if not ready:
            yield line
    check(ready, "missing AMS ready marker")


def compare_media(before, after):
    """Check ART selection only. Storage failures are reported separately."""
    control, old = audit(boot_batch(before), True, brief=True, web_launcher="verify")
    trial, new = audit(boot_batch(after), True, brief=True, web_launcher="verify", media_speed=True)
    check(control == trial, "package lists differ")
    return {"art_selection": "PASS", "packages": len(control), "verify": old, "speed": new}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--web-reuse", nargs="+", type=Path,
                        help="require all 96 installed ARM app artifacts in one first-boot uid log, oldest first")
    source.add_argument("--before", nargs="+", type=Path, help="oldest first")
    parser.add_argument("--after", nargs="+", type=Path, help="oldest first")
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument("--media-speed", action="store_true",
                            help="compare ART selection in DW verify and speed first-boot consoles")
    comparison.add_argument("--web-preopt", action="store_true",
                        help="compare two brief console logs with verify Launcher3 and only the second probe prebuilt")
    args = parser.parse_args()
    if args.web_reuse and (args.after or args.web_preopt or args.media_speed):
        parser.error("--web-reuse takes one boot only")
    if args.media_speed and not args.after:
        parser.error("--media-speed requires --after")
    if args.web_preopt and not args.after:
        parser.error("--web-preopt requires --after")
    try:
        if args.web_reuse:
            _, report = audit(stream(args.web_reuse), True, web_launcher="verify", web_reuse=True)
            print(json.dumps({"result": "PASS", **report}, indent=2))
            return 0
        if args.media_speed:
            print(json.dumps(compare_media(stream(args.before), stream(args.after)), indent=2))
            return 0
        if args.web_preopt:
            print(json.dumps(compare_web(stream(args.before), stream(args.after)), indent=2))
            return 0
        index, before = audit(stream(args.before), False)
        report = {"result": "BASELINE_ONLY", "before": before}
        if args.after:
            other, after = audit(stream(args.after), True)
            check(index == other, "package lists differ")
            report.update(result="PASS", after=after,
                          batch_seconds_difference=round(before["batch_to_last_result_s"]
                                                    - after["batch_to_last_result_s"], 6))
    except OSError:
        print("FAIL: unable to read private log", file=sys.stderr)
        return 1
    except ValueError as error:
        print("FAIL:", error, file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
