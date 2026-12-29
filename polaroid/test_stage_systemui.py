"""Protect the private priority VM when switching SystemUI builds."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import stage_systemui as ui


class StageTest(unittest.TestCase):
    def test_exactly_one_signer(self):
        digest = b"a" * 64
        line = b"Signer #1 certificate SHA-256 digest: " + digest + b"\n"
        with patch("stage_systemui.subprocess.check_output", return_value=line) as run:
            self.assertEqual(ui.certificate("signer", "apk"), digest)
            for output in (b"", line.replace(b"#1", b"#2"), line + line.replace(b"#1", b"#2")):
                run.return_value = output
                with self.assertRaisesRegex(ValueError, "one SystemUI signer"):
                    ui.certificate("signer", "apk")

    def test_wrong_owner_mode_or_label(self):
        fs = Mock()
        info = b"Type: regular Mode: 0644\nUser: 0 Group: 0"
        fs.read.return_value = info
        fs.label.return_value = ui.LABEL
        ui.metadata(fs, ui.APK)
        for key in (b"0644", b"User: 0", b"Group: 0"):
            fs.read.return_value = info.replace(key, key + b"1")
            with self.assertRaisesRegex(ValueError, "metadata"):
                ui.metadata(fs, ui.APK)
        fs.read.return_value = info
        fs.label.return_value = b"unexpected"
        with self.assertRaisesRegex(ValueError, "metadata"):
            ui.metadata(fs, ui.APK)

    def test_mismatch_before_compilation(self):
        digest = lambda data: hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as work, patch("stage_systemui.Ext4") as ext, \
                patch("stage_systemui.check"), patch("stage_systemui.metadata"), \
                patch("stage_systemui.SHARED_SHELL", (digest(b"shared"), digest(b"shared-oat"))), \
                patch("stage_systemui.SOURCE", digest(b"original")), \
                patch("stage_systemui.PRIORITY_ODEX", digest(b"oat")), \
                patch("stage_systemui.read_local", return_value=b"replacement") as read, \
                patch("stage_systemui.member", return_value=b"manifest") as manifest, \
                patch("stage_systemui.certificate", side_effect=[b"old", b"other"]), \
                patch("stage_systemui.rebuild") as build:
            args = ("disk", Path(work), "product", "apk", "signer")
            for mixed in ([b"shared", b"oat"], [b"original", b"shared-oat"]):
                ext.return_value.contents.side_effect = mixed
                with self.assertRaisesRegex(ValueError, "priority VM"):
                    ui.stage(*args)
            ext.return_value.contents.side_effect = [b"original", b"stale", b"shared", b"shared-oat",
                                                     b"original", b"oat", b"original", b"oat"]
            with self.assertRaisesRegex(ValueError, "priority VM"):
                ui.stage(*args)
            read.return_value = b"shared"
            with self.assertRaisesRegex(ValueError, "unchanged"):
                ui.stage(*args)
            read.return_value = b"replacement"
            manifest.side_effect = [b"one", b"two", b"one", b"one"]
            with self.assertRaisesRegex(ValueError, "manifest"):
                ui.stage(*args)
            with self.assertRaisesRegex(ValueError, "certificate"):
                ui.stage(*args)
            build.assert_not_called()
