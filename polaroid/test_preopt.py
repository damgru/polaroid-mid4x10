"""Portable fixtures. No private log files required."""
import os
import unittest
from check_preopt import audit, compare_media, compare_web, TARGETS, NO_CODE, PREFIX, encoded


def fixture(candidate, touch=False):
    rows = []

    def put(tag, body):
        rows.append(f"12-19 22:24:15.{len(rows):06d}  1000  697  1019 I {tag:<8}: {body}")

    put("PackageManager", "Starting boot dexopt for reason first-boot")
    put("ArtService", "Dexopting 97 packages with reason=first-boot")
    items = list(TARGETS.items()) + [("com.android.safetycenter.resources", NO_CODE)]
    items += [(f"sample.app{i}", f"/system/app/Sample{i}/Sample{i}.apk") for i in range(75)]
    if touch:
        rows[1] = rows[1].replace("97 packages", "98 packages")
        items.append(("org.mid4x10.touchprobe", "/system/app/MidTouchProbe/MidTouchProbe.apk"))
    for pkg, apk in items:
        performed = (not candidate and pkg in TARGETS) or pkg == "org.mid4x10.touchprobe"
        if performed:
            put("artd", f"GetBestInfo: {apk} has no usable artifacts")
            put("artd", f"Running dex2oat: dex2oat32 --zip-location={apk} --compiler-filter=verify "
                "--instruction-set=arm --compilation-reason=first-boot")
        elif pkg in TARGETS:
            name = apk.removeprefix("/").replace("/", "@") + "@classes.odex"
            put("artd", f"GetBestInfo: odex next to the dex file (/system/framework/oat/arm/{name})"
                " is kOatUpToDate with filter 'verify' executable 'false'")
        flags = "EXTENDED_SKIPPED_NO_DEX_CODE" if apk == NO_CODE else ""
        status = "PERFORMED" if performed else "SKIPPED"
        num = int(performed)
        put("ArtService", f"Dexopt result: [packageName = {pkg}] DexContainerFileDexoptResult{{"
            f"dexContainerFile={apk}, primaryAbi=true, abi=armeabi-v7a, actualCompilerFilter=verify, "
            f"status={status}, dex2oatWallTimeMillis={num}, dex2oatCpuTimeMillis={num}, "
            f"sizeBytes={num}, sizeBeforeBytes=0, extendedStatusFlags=[{flags}]}}")
    return rows


def web_fixture(mode):
    rows = [r.replace("MidTouchProbe", "MidWebProbe").replace("touchprobe", "webprobe")
            for r in fixture(True, touch=True)]
    index = next(i for i, r in enumerate(rows) if "sample.app0]" in r)
    root = "/system/system_ext/priv-app/Launcher3QuickStep"
    rows[index] = rows[index].replace("sample.app0", "com.android.launcher3").replace(
        "/system/app/Sample0/Sample0.apk", root + "/Launcher3QuickStep.apk")
    rows.insert(index, rows[index].split("ArtService")[0] + "artd    : GetBestInfo: odex next to the dex file ("
                + root + f"/oat/arm/Launcher3QuickStep.odex) is kOatUpToDate with filter '{mode}' executable 'false'")
    return rows, index


class AuditTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("LVDS_PREOPT_LOG"), "requires a private LVDS brightness log")
    def test_private_lvds_preopt(self):
        from sd_panel import check_android_panel
        with open(os.environ["LVDS_PREOPT_LOG"], "rb") as stream:
            log = stream.read()
        check_android_panel(log, backlight=True)
        rows, stats = audit(log.decode(errors="replace").splitlines(), True, brief=True)
        self.assertEqual(len(rows), 97)
        self.assertEqual(stats["apk_from_system"], 21)
        self.assertEqual(stats["apk_performed"], 0)

    def test_dw_media_selection_ends_at_same_server_ams_ready(self):
        rows, _ = web_fixture("verify")
        before = ["I/" + line.split(" I ", 1)[1].replace(": ", "(  697): ", 1) for line in rows]
        ready = "I/boot_progress_ams_ready(  697): 123456\r\n"
        before.append(ready)
        after = [r.replace("filter 'verify'", "filter 'speed'") if "@MediaProvider.apk@" in r else r
                 for r in before]
        install = "I/artd(  729): Running dex2oat: dex2oat32 --compilation-reason=install"
        report = compare_media(before, after + [install])
        self.assertEqual(report["packages"], 98)
        self.assertIsNone(report["speed"]["batch_to_last_result_s"])
        for bad in (before, after[:-1], after + [ready], after + before,
                    after[:-1] + [ready.replace("697", "700")],
                    after[:-1] + [install, ready], after[:-2] + [ready, after[-2]],
                    [r.replace("sample.app1]", "another.app1]") for r in after]):
            with self.assertRaises(ValueError):
                compare_media(before, bad)

    def test_only_media_provider_uses_speed(self):
        rows = [line.replace("filter 'verify'", "filter 'speed'") if "@MediaProvider.apk@" in line else line
                for line in fixture(True)]
        _, stats = audit(rows, True, media_speed=True)
        self.assertEqual(stats["apk_from_system"], 21)
        with self.assertRaises(ValueError):
            audit(rows, True)
        with self.assertRaises(ValueError):
            audit(fixture(True), True, media_speed=True)
        with self.assertRaises(ValueError):
            audit(fixture(False), False, media_speed=True)
        with self.assertRaises(ValueError):
            audit([line.replace("filter 'verify'", "filter 'speed'") for line in rows], True, media_speed=True)

    def test_web_probe_requires_matching_prebuilt_launcher(self):
        for mode in ("verify", "speed"):
            rows, index = web_fixture(mode)
            _, stats = audit(rows, True, web_launcher=mode)
            self.assertEqual((stats["apk_performed"], stats["apk_from_system"]), (1, 22))
            for wrong in (None, "speed" if mode == "verify" else "verify", "unknown"):
                with self.assertRaises(ValueError):
                    audit(rows, True, web_launcher=wrong)
            with self.assertRaises(ValueError):
                audit(rows, True, touch=True, web_launcher=mode)
            for i, old, new in ((index, "kOatUpToDate", "kOatOutOfDate"), (index, "697", "777"),
                                (index + 1, "SKIPPED", "PERFORMED"), (index + 1, "sizeBytes=0", "sizeBytes=1"),
                                (index + 1, "com.android.launcher3", "sample.app0")):
                bad = rows.copy()
                bad[i] = bad[i].replace(old, new)
                with self.assertRaises(ValueError):
                    audit(bad, True, web_launcher=mode)

    def test_prebuilt_web_probe_never_runs_dex2oat(self):
        for mode in ("verify", "speed"):
            control, _ = web_fixture(mode)
            kwargs = dict(web_launcher=mode, web_preopt=True)
            with self.assertRaises(ValueError):
                audit(control, True, **kwargs)
            rows = control[:-3]
            info = (control[-3].split("GetBestInfo:")[0] + "GetBestInfo: odex next to the dex file "
                    "(/system/app/MidWebProbe/oat/arm/MidWebProbe.odex)"
                    " is kOatUpToDate with filter 'verify' executable 'false'")
            result = control[-1].replace("PERFORMED", "SKIPPED").replace("Millis=1", "Millis=0").replace(
                "sizeBytes=1", "sizeBytes=0")
            rows += [info, result]
            packages, stats = audit(rows, True, **kwargs)
            self.assertEqual(len(packages), 98)
            self.assertEqual((stats["apk_performed"], stats["apk_from_system"], stats["dex2oat_wall_sum_ms"]),
                             (0, 23, 0))
            def console(lines):
                return ["I/" + line.split(" I ", 1)[1].replace(": ", "(  697): ", 1) for line in lines]

            brief = console(rows)
            before = console(control)
            if mode == "verify":
                report = compare_web(before, brief)
                self.assertEqual(report["packages"], 98)
                self.assertEqual(report["before"]["dex2oat_wall_sum_ms"], 1)
                self.assertEqual(report["after"]["dex2oat_wall_sum_ms"], 0)
                with self.assertRaisesRegex(ValueError, "package lists differ"):
                    compare_web(before, [line.replace("sample.app1]", "another.app1]") for line in brief])
                with self.assertRaises(ValueError):
                    compare_web(brief, before)
            else:
                with self.assertRaises(ValueError):
                    compare_web(before, brief)
            self.assertEqual(audit(brief, True, brief=True, **kwargs)[1]["apk_from_system"], 23)
            with self.assertRaises(ValueError):
                audit(rows, True, web_launcher=mode)
            with self.assertRaises(ValueError):
                audit(rows, True, web_preopt=True)
            for tail in ([result], [info, control[-2], result], [info, info, result],
                         [info.replace("verify", "speed"), result], [info.replace("arm/", "arm64/"), result],
                         [info.replace("kOatUpToDate", "kOatOutOfDate"), result],
                         [info, result.replace("SKIPPED", "PERFORMED")],
                         [info, result.replace("sizeBytes=0", "sizeBytes=1")]):
                with self.assertRaises(ValueError):
                    audit(rows[:-2] + tail, True, **kwargs)

    def test_only_explicit_touch_build_compiles_one_extra_apk(self):
        rows = fixture(True, touch=True)
        results, stats = audit(rows, True, touch=True)
        self.assertEqual(len(results), 98)
        self.assertEqual(stats["apk_performed"], 1)
        self.assertEqual(stats["apk_from_system"], 21)
        with self.assertRaises(ValueError):
            audit(rows, True)
        for bad in (fixture(True), rows[:-1], rows[:-2] + rows[-1:],
                    [r.replace("org.mid4x10.touchprobe", "other") for r in rows],
                    [r.replace("MidTouchProbe", "Other") for r in rows],
                    [r.replace("PERFORMED", "SKIPPED") for r in rows]):
            with self.assertRaises(ValueError):
                audit(bad, True, touch=True)

    def test_brief_serial_keeps_order_without_claiming_duration(self):
        for candidate in (False, True):
            rows = []
            for line in fixture(candidate):
                tag, body = line.split(" I ", 1)[1].split(": ", 1)
                rows.append(f"I/{tag}(  697): {body}\r\n")
            rows[-1] = rows[-1].rstrip() + "[  241.652207] read descriptors\r\n"
            results, stats = audit(rows, candidate, brief=True)
            self.assertEqual(len(results), 97)
            self.assertIsNone(stats["batch_to_last_result_s"])
            for bad in (rows[1:], rows[:-1], rows[::-1], rows + rows,
                        rows[:-1] + [rows[-1].replace("read descriptors", "unexpected")]):
                with self.assertRaises(ValueError):
                    audit(bad, candidate, brief=True)

    def test_usb_after_complete_selection_only(self):
        rows = ["I/" + line.split(" I ", 1)[1].replace(": ", "(  697): ", 1)
                for line in fixture(True)]
        i = next(i for i, line in enumerate(rows) if "GetBestInfo:" in line)
        clean = rows[i].rstrip()
        for kind in ("descriptors", "strings"):
            suffix = "[  284.656454] read " + kind
            rows[i] = clean + suffix
            self.assertEqual(len(audit(rows, True, brief=True)[0]), 97)
            for bad in (clean[:-1] + suffix, clean + suffix + "!", clean + suffix * 2,
                        clean.replace("kOatUpToDate", "kOatOutOfDate") + suffix,
                        clean + " mismatch" + suffix):
                rows[i] = bad
                with self.assertRaises(ValueError):
                    audit(rows, True, brief=True)

    def test_init_after_complete_result_only(self):
        rows = ["I/" + line.split(" I ", 1)[1].replace(": ", "(  697): ", 1)
                for line in fixture(True)]
        i = next(i for i, line in enumerate(rows) if "Dexopt result:" in line)
        clean = rows[i].rstrip()
        suffix = ("[  277.592499] init: Service 'exec 14 (/system/bin/extra_free_kbytes.sh 7200)' "
                  "(pid 800) exited with status 0 oneshot service took 5.452000 seconds in background")
        rows[i] = clean + suffix
        self.assertEqual(len(audit(rows, True, brief=True)[0]), 97)
        for bad in (clean[:-1] + suffix, clean + suffix + "!", clean + suffix * 2,
                    clean + suffix.replace("status 0", "status 1"), clean + suffix.replace("7200", "1")):
            rows[i] = bad
            with self.assertRaises(ValueError):
                audit(rows, True, brief=True)

    def test_avatar_library_order(self):
        from preopt_avatar import contexts
        old, new = contexts({"/system/framework/android.test.base.jar": 10,
                             "/system_ext/framework/androidx.window.extensions.jar": 20,
                             "/system_ext/framework/androidx.window.sidecar.jar": 30})
        self.assertTrue(old.endswith("#PCL[/system/framework/android.test.base.jar*10]}"))
        self.assertEqual(new, "PCL[]{PCL[/system/framework/android.test.base.jar*10]#"
                         "PCL[/system_ext/framework/androidx.window.extensions.jar*20]#"
                         "PCL[/system_ext/framework/androidx.window.sidecar.jar*30]}")

    def test_full_web_reuse_requires_actual_selection(self):
        rows, _ = web_fixture("verify")
        for n in range(1, 75):
            i = next(i for i, row in enumerate(rows) if f"sample.app{n}]" in row)
            rows.insert(i, rows[i].split("ArtService")[0] +
                        f"artd    : GetBestInfo: odex next to the dex file (/system/app/Sample{n}/oat/arm/"
                        f"Sample{n}.odex) is kOatUpToDate with filter 'verify' executable 'false'")
        rows = [r.replace(" 1000 ", " artd ") if " I artd " in r else r for r in rows]

        def verify(data):
            return audit(data, True, web_launcher="verify", web_reuse=True)[1]

        self.assertEqual(verify(rows)["apk_from_system"], 96)
        i = next(i for i, row in enumerate(rows) if "Sample3.odex" in row)
        for replacement in ([], [rows[i]] * 2, [rows[i].replace("697", "777")],
                            [rows[i].replace(" artd ", " shell ", 1)],
                            [rows[i].replace("Sample3.odex", "Other.odex")],
                            [rows[i].replace("kOatUpToDate", "kOatBootImageOutOfDate")],
                            [rows[i].replace("kOatUpToDate", "kOatContextOutOfDate")]):
            with self.assertRaises(ValueError):
                verify(rows[:i] + replacement + rows[i + 1:])
        with self.assertRaises(ValueError):
            verify(rows[:i] + [rows[i + 1], rows[i]] + rows[i + 2:])

    def test_pair(self):
        old, a = audit(fixture(False), False)
        new, b = audit(fixture(True), True)
        self.assertEqual(old, new)
        self.assertEqual((a["apk_performed"], b["apk_from_system"]), (21, 21))

    def test_partial_or_mixed(self):
        for mode in (False, True):
            rows = fixture(mode)
            for bad in (rows[1:], rows[:-1], rows[:2]+rows[3:], rows+rows, rows+[rows[-1]],
                        rows[:2]+list(reversed(rows[2:])), fixture(not mode)):
                with self.assertRaises(ValueError):
                    audit(bad, mode)

    def test_spoofed_candidate(self):
        orig = "\n".join(fixture(True))
        for old, new in [
            (PREFIX, "/data/dalvik-cache/arm/"), (PREFIX, PREFIX+"64/"),
            ("kOatUpToDate", "kOatBootImageOutOfDate"),
            ("filter 'verify'", "filter 'speed'"), ("'false'", "'true'"),
            ("@classes.odex", "@classes.vdex"), ("CP2A.260605.016", "CP2A.260605.017"),
            ("extendedStatusFlags=[]", "extendedStatusFlags=[EXTENDED_SKIPPED_NO_DEX_CODE]"),
            ("status=SKIPPED", "status=PERFORMED"), ("dex2oatWallTimeMillis=0", "dex2oatWallTimeMillis=1"),
            ("first-boot", "boot-after-ota"), ("abi=armeabi-v7a", "abi=arm64-v8a"),
            ("primaryAbi=true", "primaryAbi=false"), ("packageName = ", "packageName = wrong."),
            ("GetBestInfo:", "INFO:"), ("actualCompilerFilter=verify", "actualCompilerFilter=speed"),
            ("artd    :", "app     :"), ("97 packages", "96 packages"),
            ("'false'", "'false': mismatch"), ("GetBestInfo:", "Running dex2oat:"),
        ]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, orig)
                with self.assertRaises(ValueError):
                    audit(orig.replace(old, new, 1).splitlines(), True)

    def test_wrong_target(self):
        orig = fixture(True)
        a, b = list(TARGETS.values())[:2]
        with self.assertRaises(ValueError):
            audit([r.replace(encoded(a), encoded(b)) for r in orig], True)

    def test_baseline_requires_running(self):
        orig = fixture(False)
        with self.assertRaises(ValueError):
            audit([r for r in orig if "Running dex2oat:" not in r], False)

    def test_mixed_art_process(self):
        for mode in (False, True):
            rows = fixture(mode)
            rows[2] = rows[2].replace("697", "777")
            with self.assertRaises(ValueError):
                audit(rows, mode)

    def test_stale_evidence(self):
        rows = fixture(True)
        rows[2] = rows[2].replace("12-19", "12-18")
        with self.assertRaises(ValueError):
            audit(rows, True)

    def test_candidate_rejects_recompilation(self):
        orig = fixture(True)
        orig.insert(3, fixture(False)[3])
        with self.assertRaises(ValueError):
            audit(orig, True)


if __name__ == "__main__":
    unittest.main()
