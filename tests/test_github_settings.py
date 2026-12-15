import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from panel_metrics.hooks import github as github_settings


class GithubSettingsTest(unittest.TestCase):
    def test_pat_status_never_returns_token(self):
        token = "github_pat_" + "a" * 40
        with mock.patch.dict(os.environ, {"PANEL_METRICS_GITHUB_PAT": token}, clear=False):
            status = github_settings.pat_status({})
        self.assertTrue(status["configured"])
        self.assertEqual(status["source"], "env")
        self.assertNotIn(token, str(status))
        self.assertNotIn("length", str(status))

    def test_invalid_pat_is_not_exposed(self):
        with mock.patch.dict(os.environ, {"PANEL_METRICS_GITHUB_PAT": "not-a-token"}, clear=False):
            status = github_settings.pat_status({})
        self.assertFalse(status["configured"])
        self.assertEqual(status["source"], "invalid")
        self.assertNotIn("not-a-token", str(status))

    def test_oauth_token_is_accepted_without_leaking(self):
        token = "gho_" + "f" * 36
        with mock.patch.dict(os.environ, {"PANEL_METRICS_GITHUB_PAT": token}, clear=False):
            status = github_settings.pat_status({})
        self.assertTrue(status["configured"])
        self.assertEqual(status["source"], "env")
        self.assertNotIn(token, str(status))

    def test_load_config_defaults_without_pat(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {"github_repo": "santadygo/panel-metrics", "github_workflow": "collect.yml",
                   "github_ref": "main", "github_pat_file": str(Path(tmp) / "missing")}
            with mock.patch.dict(
                os.environ, {"PANEL_METRICS_GITHUB_PAT": "", "GITHUB_PAT": ""}, clear=False
            ):
                result = github_settings.load_config(cfg)
            self.assertFalse(result["pat"]["configured"])
            self.assertFalse(result["verified"])
            self.assertEqual(result["repository"], "santadygo/panel-metrics")
            self.assertEqual(result["workflow"], "collect.yml")
            self.assertEqual(result["ref"], "main")

    def test_dispatch_refuses_without_pat(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {
                "github_repo": "santadygo/panel-metrics",
                "github_pat_file": str(Path(tmp) / "missing"),
            }
            with mock.patch.dict(
                os.environ, {"PANEL_METRICS_GITHUB_PAT": "", "GITHUB_PAT": ""}, clear=False
            ):
                with self.assertRaises(github_settings.GithubConfigError):
                    github_settings.dispatch(cfg)

    def test_load_config_autofills_repo_and_workflow_without_leaking_pat(self):
        token = "github_pat_" + "c" * 40
        responses = [
            (200, {"full_name": "santadygo/panel-metrics", "default_branch": "main"}),
            (200, {"path": ".github/workflows/collect.yml", "name": "panel-metrics collect"}),
        ]
        with mock.patch.dict(os.environ, {"PANEL_METRICS_GITHUB_PAT": token}, clear=False):
            with mock.patch.object(github_settings, "_request_json", side_effect=responses) as call:
                result = github_settings.load_config({
                    "github_repo": "santadygo/panel-metrics",
                    "github_workflow": "collect.yml",
                    "github_ref": "main",
                })
        self.assertTrue(result["verified"])
        self.assertEqual(result["repository"], "santadygo/panel-metrics")
        self.assertEqual(result["workflow"], "collect.yml")
        self.assertEqual(result["default_branch"], "main")
        self.assertNotIn(token, str(result))
        self.assertEqual(call.call_count, 2)

    def test_dispatch_posts_without_leaking_pat(self):
        token = "github_pat_" + "d" * 40
        with mock.patch.dict(os.environ, {"PANEL_METRICS_GITHUB_PAT": token}, clear=False):
            with mock.patch.object(github_settings, "_request_json", return_value=(204, {})) as call:
                result = github_settings.dispatch({
                    "github_repo": "santadygo/panel-metrics",
                    "github_workflow": "collect.yml",
                    "github_ref": "main",
                })
        self.assertEqual(result["http_status"], 204)
        self.assertNotIn(token, str(result))
        self.assertEqual(call.call_args.kwargs["method"], "POST")
        self.assertEqual(call.call_args.kwargs["payload"], {"ref": "main"})


    def test_runs_returns_only_display_fields(self):
        token = "github_pat_" + "e" * 40
        response = (200, {"workflow_runs": [
            {
                "id": 9, "name": "collect", "display_title": "manual run",
                "status": "completed", "conclusion": "success", "event": "workflow_dispatch",
                "head_branch": "main", "run_number": 12,
                "created_at": "2026-11-17T10:00:00Z", "updated_at": "2026-11-17T10:02:00Z",
                "html_url": "https://github.com/santadygo/panel-metrics/actions/runs/9",
                "path": ".github/workflows/collect.yml",
            },
            {
                "id": 8, "name": "other", "path": ".github/workflows/other.yml",
                "status": "completed", "conclusion": "failure",
            },
        ]})
        with mock.patch.dict(os.environ, {"PANEL_METRICS_GITHUB_PAT": token}, clear=False):
            with mock.patch.object(github_settings, "_request_json", return_value=response):
                result = github_settings.runs({
                    "github_repo": "santadygo/panel-metrics",
                    "github_workflow": "collect.yml",
                    "github_ref": "main",
                })
        self.assertTrue(result["configured"])
        self.assertEqual(len(result["runs"]), 1)
        self.assertEqual(result["runs"][0]["conclusion"], "success")
        self.assertNotIn(token, str(result))
        self.assertNotIn("workflow_runs", str(result))


if __name__ == "__main__":
    unittest.main()
