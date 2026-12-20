import unittest

from accept_apps import check


class AcceptAppsTest(unittest.TestCase):
    def test_exact_package_and_launcher(self):
        def run(command):
            self.assertIn("--user 0", command)
            package = command.split()[-1]
            self.assertIn(package, ("com.android.chrome", "com.google.android.youtube"))
            if command.startswith("pm list packages"):
                return "package:" + package + "\n"
            self.assertIn("resolve-activity --brief --components", command)
            self.assertIn("android.intent.category.LAUNCHER -p ", command)
            return package + "/.Main\n"

        self.assertTrue(all(check(run).values()))

    def test_package_and_resolution_are_separate(self):
        def run(command):
            if command.startswith("pm list"):
                return "package:com.android.chrome.beta\npackage:com.google.android.youtube"
            return "com.google.android.youtube.kids/.HomeActivity"

        self.assertEqual(check(run), {
            "apps_chrome_installed": False, "apps_chrome_launcher": False,
            "apps_youtube_installed": True, "apps_youtube_launcher": False,
        })

    def test_missing_package_service(self):
        self.assertFalse(any(check(lambda _: None).values()))
