import contextlib
import io
import json
import os
import runpy
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch


class DeploymentPermissionsTest(unittest.TestCase):
    def run_preflight(self, denied=None):
        calls = []

        def respond(request, timeout):
            permissions = json.loads(request.data)["permissions"]
            calls.append((request.full_url, permissions))
            if "run.googleapis.com" in request.full_url and "run.operations.get" in permissions:
                raise urllib.error.HTTPError(request.full_url, 400, "Invalid permission for this resource", {},
                                             io.BytesIO(b'{"error":{"message":"Permission run.operations.get is not valid for this resource."}}'))
            # Project-scoped grants deliberately contain no Cloud Run permissions.
            if "cloudresourcemanager" in request.full_url:
                granted = [p for p in permissions if not p.startswith("run.")]
            else:
                granted = [p for p in permissions if p != denied]
            return contextlib.closing(io.BytesIO(json.dumps({"permissions": granted}).encode()))

        with patch.dict(os.environ, {"GCP_PROJECT_ID": "test-project", "GCP_REGION": "us-west1", "GITHUB_STEP_SUMMARY": os.devnull}), \
             patch("subprocess.check_output", return_value="temporary-test-token"), \
             patch("urllib.request.urlopen", side_effect=respond), \
             contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(Path(__file__).with_name("check-deploy-permissions.py")))
        return calls

    def test_resource_scoped_access_is_sufficient(self):
        calls = self.run_preflight()
        run_checks = [(url, ps) for url, ps in calls if "run.googleapis.com" in url]
        self.assertEqual(len(run_checks), 2)
        for url, permissions in run_checks:
            self.assertNotIn("run.services.setIamPolicy", permissions)
            self.assertFalse(any(p.endswith(".create") for p in permissions))
            self.assertNotIn("run.operations.get", permissions)

    def test_missing_worker_execution_permission_blocks_deployment(self):
        with self.assertRaises(SystemExit) as error:
            self.run_preflight(denied="run.jobs.run")
        self.assertEqual(error.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
