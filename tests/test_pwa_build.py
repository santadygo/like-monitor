import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import build_pwa_site


class PwaBuildVerificationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.site = Path(self.temp.name) / "site"
        self.site.mkdir()
        self.output = mock.patch.object(build_pwa_site, "OUT", self.site)
        self.output.start()
        self.addCleanup(self.output.stop)
        for name in ("index.html", "runtime-config.js", "static-api.js", "sw.js", "icon-192.png", "icon-512.png"):
            (self.site / name).write_text("ok", encoding="utf-8")
        (self.site / "manifest.webmanifest").write_text(
            json.dumps({"start_url": "./"}), encoding="utf-8"
        )

    def test_accepts_relative_manifest_and_complete_shell(self):
        build_pwa_site.verify_public_site()

    def test_rejects_missing_offline_icon(self):
        (self.site / "icon-192.png").unlink()
        with self.assertRaisesRegex(SystemExit, "icon-192.png"):
            build_pwa_site.verify_public_site()

    def test_rejects_tokens_without_printing_their_values(self):
        token = "github_pat_" + "A" * 30
        (self.site / "mobile.json").write_text(json.dumps({"value": token}), encoding="utf-8")
        with self.assertRaises(SystemExit) as caught:
            build_pwa_site.verify_public_site()
        self.assertNotIn(token, str(caught.exception))

    def test_rejects_absolute_manifest_start_url(self):
        (self.site / "manifest.webmanifest").write_text(
            json.dumps({"start_url": "/panel-metrics/"}), encoding="utf-8"
        )
        with self.assertRaisesRegex(SystemExit, "相对路径"):
            build_pwa_site.verify_public_site()


if __name__ == "__main__":
    unittest.main()
