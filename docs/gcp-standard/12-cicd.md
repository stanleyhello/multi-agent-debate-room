# 12 — CI/CD

Normative for every app. One GitHub Actions workflow tests every change and, on `main`, releases it to Cloud Run and
Firebase Hosting through the identities and scripts created in `11-iam-and-infra.md`. The pipeline holds no stored
credential: it authenticates with Workload Identity Federation and uses no GitHub secret at all.

## Requirements

| ID | Requirement |
|----|-------------|
| CI-1 | One workflow, `.github/workflows/deploy.yml`, with two jobs. **`check`** runs on every pull request and every push to `main`. **`deploy`** runs only for a push (or a manual run) of `main`, and only after `check` passed. |
| CI-2 | `check` is the required status check on `main` (branch protection, below). Before anything is deployed it validates `infra/` (`deploy.sh validate`, `shellcheck`), runs the script tests, `ruff` and the mid-tier suite against a PostgreSQL service of the production major version, the frontend typecheck and build, the Playwright browser suite, and a build and smoke test of the production container (TS-9). |
| CI-3 | Every action is pinned to a full commit SHA with its release in a trailing comment. Never `@main` or a moving tag such as `@v4`. `.github/dependabot.yml` proposes updates; they arrive as pull requests, so `check` tests them. |
| CI-4 | Least privilege. The workflow declares `permissions: contents: read`; only `deploy` adds `id-token: write`. Checkouts use `persist-credentials: false`. The only repository settings used are two public **variables**, `WIF_PROVIDER` and `DEPLOYER_SA`; there are no secrets to leak. |
| CI-5 | Pull requests, including those from forks, never receive cloud credentials. `pull_request_target` and `workflow_run` triggers are forbidden for anything that deploys. The Workload Identity provider enforces this a second time (IN-3). |
| CI-6 | The workflow repeats no setting. The project, region, slug, image path and public URLs come from `infra/config.sh` and `infra/prod.env` by sourcing `infra/lib.sh`. |
| CI-7 | One image per commit: built once in `deploy`, tagged with the commit SHA, and deployed **by digest** to the API service and to all three jobs. |
| CI-8 | `deploy` runs, in this order: permission preflight, build and push, `infra/deploy.sh release` (migrate job, API, worker job, admin job), `/health` and `/health/db`, the frontend build with the real API URL, the CSP substitution, `firebase deploy --only hosting`, and the live smoke test. Any failure stops the pipeline at that step. |
| CI-9 | Releases never overlap. Runs queue (`cancel-in-progress: false`) instead of cancelling a deployment half way. Only superseded pull-request runs are cancelled. |
| CI-10 | Schema changes follow expand/contract (DB-7, below): the migration runs before the new API revision starts, the previous revision keeps serving if the release fails, and a rollback returns to it. |
| CI-11 | The pipeline creates no infrastructure, changes no IAM policy and reads no secret. A missing resource or grant fails the preflight with a list; a human repairs it with the `infra/` scripts. |

## The pipeline

```
pull request ──► check            (the required status; nothing is deployed, no credentials exist)

push to main ──► check ──► deploy
                            ├─ read infra/config.sh and infra/prod.env; log in to Google with Workload Identity Federation
                            ├─ permission preflight             (testIamPermissions: reads only, lists what is missing)
                            ├─ docker build + push              <region>-docker.pkg.dev/<project>/<app>-images/<app>-api:<sha>  → digest
                            ├─ infra/deploy.sh release <digest> migrate job → run it → API service → worker job → admin job
                            ├─ curl /health and /health/db      (the new revision reaches PostgreSQL with IAM authentication)
                            ├─ frontend build with VITE_API_URL; put the API origin into the CSP in firebase.json
                            ├─ firebase deploy --only hosting
                            └─ Playwright smoke tests against the live site (smoke.spec.ts only)
```

## Files

**File: `.github/workflows/deploy.yml`**

```yaml
name: CI and deploy

on:
  push:
    branches: [main]
    paths-ignore:
      - '**.md'
      - 'docs/**'
  pull_request:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: deploy-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

defaults:
  run:
    shell: bash

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 25
    services:
      postgres:
        image: postgres:18
        env:
          POSTGRES_PASSWORD: postgres
        ports:
          - 5432:5432
        options: >-
          --health-cmd "pg_isready -U postgres"
          --health-interval 5s
          --health-timeout 5s
          --health-retries 12
    env:
      TEST_ADMIN_DSN: postgresql://postgres:postgres@127.0.0.1:5432/postgres
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
        with:
          python-version: '3.12'
          cache: pip
          cache-dependency-path: |
            midtier/requirements.txt
            midtier/requirements-dev.txt
      - uses: actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1 # v7.1.0
        with:
          node-version: '22'
          cache: npm
          cache-dependency-path: frontend/package-lock.json
      - name: Validate the infrastructure settings
        run: bash infra/deploy.sh validate
      - name: Lint the shell scripts
        run: shellcheck infra/*.sh
      - name: Test the scripts
        run: python3 -m unittest discover -s scripts -v
      - name: Lint and test the mid-tier
        working-directory: midtier
        run: |
          python -m venv .venv
          .venv/bin/pip install --quiet -r requirements-dev.txt
          .venv/bin/ruff check .
          .venv/bin/ruff check --config ruff.toml ../scripts
          .venv/bin/python -m unittest discover -s tests -t . -v 2>&1 | tee "${RUNNER_TEMP}/unittest.log"
          if grep -q 'skipped=' "${RUNNER_TEMP}/unittest.log"; then
            echo "::error::Tests were skipped. In CI every test must run: check that TEST_ADMIN_DSN reaches the PostgreSQL service."
            exit 1
          fi
      - name: Typecheck, build and run the browser tests
        working-directory: frontend
        env:
          E2E_PYTHON: ${{ github.workspace }}/midtier/.venv/bin/python
        run: |
          npm ci
          npm run build
          npx playwright install --with-deps chromium
          npm test
      - name: Keep the browser test report
        if: failure()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: browser-test-report
          path: |
            frontend/playwright-report
            frontend/test-results
          retention-days: 7
          if-no-files-found: ignore
      - name: Build the production image and smoke-test it
        run: |
          docker build -f midtier/Dockerfile -t ci-api .
          docker run --rm ci-api python -c "
          from app.jobs.migrate import find_migrations_dir, load_migrations
          from app.settings import Settings
          found = load_migrations(find_migrations_dir(Settings()))
          assert found, 'the image contains no migrations'
          print(len(found), 'migrations are in the image')
          "
          docker run -d --name ci-api -e PORT=8090 -p 8090:8090 ci-api
          trap 'docker logs ci-api; docker rm -f ci-api' EXIT
          curl --fail --retry 10 --retry-all-errors --retry-delay 1 --max-time 5 http://127.0.0.1:8090/health

  deploy:
    needs: check
    if: github.ref == 'refs/heads/main' && github.event_name != 'pull_request'
    runs-on: ubuntu-latest
    timeout-minutes: 30
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1 # v7.1.0
        with:
          node-version: '22'
      - name: Read the infrastructure settings
        run: |
          source infra/lib.sh
          load_prod_env
          {
            echo "APP_SLUG=${APP}"
            echo "GCP_PROJECT_ID=${PROJECT_ID}"
            echo "GCP_REGION=${REGION}"
            echo "IMAGE_BASE=${IMAGE_BASE}"
            echo "APP_BASE_URL=$(prod_env_value APP_BASE_URL)"
            echo "GOOGLE_OAUTH_CLIENT_ID=$(prod_env_value GOOGLE_OAUTH_CLIENT_ID)"
          } >> "${GITHUB_ENV}"
      - name: Require the Workload Identity variables
        env:
          WIF_PROVIDER: ${{ vars.WIF_PROVIDER }}
          DEPLOYER_SA: ${{ vars.DEPLOYER_SA }}
        run: |
          if [[ -z "${WIF_PROVIDER}" || -z "${DEPLOYER_SA}" ]]; then
            echo "::error::The repository variables WIF_PROVIDER and DEPLOYER_SA are not set. Run infra/40-github-wif.sh (11-iam-and-infra.md)."
            exit 1
          fi
      - uses: google-github-actions/auth@7c6bc770dae815cd3e89ee6cdf493a5fab2cc093 # v3
        with:
          project_id: ${{ env.GCP_PROJECT_ID }}
          workload_identity_provider: ${{ vars.WIF_PROVIDER }}
          service_account: ${{ vars.DEPLOYER_SA }}
          create_credentials_file: true
          cleanup_credentials: true
      - uses: google-github-actions/setup-gcloud@aa5489c8933f4cc7a4f7d45035b3b1440c9c10db # v3
      - name: Check the deployment permissions
        run: python3 scripts/check_deploy_permissions.py
      - name: Build and push the image
        id: image
        run: |
          gcloud auth configure-docker "${GCP_REGION}-docker.pkg.dev" --quiet
          tag="${IMAGE_BASE}:${GITHUB_SHA}"
          docker build -f midtier/Dockerfile -t "${tag}" .
          docker push "${tag}"
          digest="$(docker inspect --format='{{index .RepoDigests 0}}' "${tag}")"
          [[ "${digest}" == *@sha256:* ]] || { echo "::error::Could not read the digest of the pushed image."; exit 1; }
          echo "reference=${digest}" >> "${GITHUB_OUTPUT}"
      - name: Release (migrate, then the API and the jobs)
        id: release
        env:
          IMAGE: ${{ steps.image.outputs.reference }}
        run: |
          bash infra/deploy.sh release "${IMAGE}"
          url="$(bash infra/deploy.sh url)"
          [[ "${url}" =~ ^https://[A-Za-z0-9.-]+$ ]] || { echo "::error::Unexpected API URL '${url}'."; exit 1; }
          echo "api_url=${url}" >> "${GITHUB_OUTPUT}"
      - name: Check the API and its database connection
        env:
          API_URL: ${{ steps.release.outputs.api_url }}
        run: |
          curl --fail --silent --show-error --retry 6 --retry-all-errors --retry-delay 5 --max-time 20 "${API_URL}/health"
          echo
          curl --fail --silent --show-error --retry 6 --retry-all-errors --retry-delay 5 --max-time 20 "${API_URL}/health/db"
          echo
      - name: Build the frontend for production
        working-directory: frontend
        env:
          VITE_API_URL: ${{ steps.release.outputs.api_url }}
          VITE_GOOGLE_CLIENT_ID: ${{ env.GOOGLE_OAUTH_CLIENT_ID }}
        run: |
          npm ci
          npm run build
      - name: Put the API origin into the Content-Security-Policy
        env:
          API_URL: ${{ steps.release.outputs.api_url }}
        run: |
          if ! grep -q '__API_ORIGIN__' firebase.json; then
            echo "::error::firebase.json has no __API_ORIGIN__ placeholder, so the page could never call the API (02-frontend.md)."
            exit 1
          fi
          sed -i "s|__API_ORIGIN__|${API_URL}|g" firebase.json
          python3 -m json.tool firebase.json > /dev/null
          grep -qF "${API_URL}" firebase.json
      - name: Deploy the frontend to Firebase Hosting
        run: npx --yes firebase-tools@15.33.0 deploy --only hosting --project "${GCP_PROJECT_ID}" --message "${GITHUB_SHA}" --non-interactive
      - name: Smoke-test the live site
        working-directory: frontend
        env:
          E2E_BASE_URL: ${{ env.APP_BASE_URL }}
          E2E_API_URL: ${{ steps.release.outputs.api_url }}
        run: |
          npx playwright install --with-deps chromium
          npm test
      - name: Keep the smoke test report
        if: failure()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: smoke-test-report
          path: |
            frontend/playwright-report
            frontend/test-results
          retention-days: 7
          if-no-files-found: ignore
      - name: Summarize the release
        env:
          IMAGE: ${{ steps.image.outputs.reference }}
          API_URL: ${{ steps.release.outputs.api_url }}
        run: |
          {
            echo '### Released'
            echo
            echo "* Commit: \`${GITHUB_SHA}\`"
            echo "* Image: \`${IMAGE}\`"
            echo "* Site: ${APP_BASE_URL}"
            echo "* API: ${API_URL}/health"
          } >> "${GITHUB_STEP_SUMMARY}"
      - name: Explain what a failed release leaves behind
        if: failure()
        run: |
          {
            echo '### Release failed'
            echo
            echo 'Nothing is rolled back automatically. Read the failing step, then see "Where a failed release leaves you" in docs/gcp-standard/12-cicd.md.'
          } >> "${GITHUB_STEP_SUMMARY}"
```

**File: `.github/dependabot.yml`**

```yaml
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
    groups:
      actions:
        patterns: ['*']
  - package-ecosystem: npm
    directory: /frontend
    schedule:
      interval: weekly
  - package-ecosystem: pip
    directory: /midtier
    schedule:
      interval: weekly
  - package-ecosystem: docker
    directory: /midtier
    schedule:
      interval: weekly
```

**File: `scripts/check_deploy_permissions.py`**

```python
"""Read-only IAM preflight for the deploy job.

Asks Google (testIamPermissions) whether the deployer service account can do everything infra/deploy.sh
and the Firebase CLI are about to do, so a missing grant stops the release in seconds with a readable list
instead of half way through it. It changes nothing.

Environment: GCP_PROJECT_ID, GCP_REGION and APP_SLUG. Credentials: the token that
`gcloud auth print-access-token` returns after the workflow's Workload Identity Federation login.
Exit code: 0 ready, 1 not ready, 2 bad settings.
"""

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

TIMEOUT_SECONDS = 30

SETTING_PATTERNS = {
    "GCP_PROJECT_ID": re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]"),
    "GCP_REGION": re.compile(r"[a-z]+-[a-z]+[0-9]+"),
    "APP_SLUG": re.compile(r"[a-z][a-z0-9]{2,15}"),
}

PROJECT_PERMISSIONS = [
    "serviceusage.services.use",
    "serviceusage.services.get",
    "resourcemanager.projects.get",
    "firebase.projects.get",
    "firebasehosting.sites.get",
    "firebasehosting.sites.update",
    "apikeys.keys.list",
    "apikeys.keys.get",
]
# The service and jobs already exist (50-first-deploy.sh), so scoped update rights are enough: no project-wide
# Cloud Run role, no create, no setIamPolicy. run.operations.get is not valid in these requests (HTTP 400).
SERVICE_PERMISSIONS = ["run.services.get", "run.services.update"]
JOB_PERMISSIONS = ["run.jobs.get", "run.jobs.update"]
# CI executes only the migrate job; the worker runs from Cloud Scheduler and the admin job from a person.
MIGRATE_JOB_PERMISSIONS = ["run.jobs.run", "run.executions.get", "run.executions.list"]
REPOSITORY_PERMISSIONS = [
    "artifactregistry.repositories.downloadArtifacts",
    "artifactregistry.repositories.uploadArtifacts",
]


def read_settings() -> tuple[str, str, str] | None:
    values = {name: os.environ.get(name, "") for name in SETTING_PATTERNS}
    bad = [name for name, pattern in SETTING_PATTERNS.items() if not pattern.fullmatch(values[name])]
    if bad:
        print(f"::error::Missing or malformed settings: {', '.join(bad)}")
        return None
    return values["GCP_PROJECT_ID"], values["GCP_REGION"], values["APP_SLUG"]


def access_token() -> str:
    token = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
    print(f"::add-mask::{token}")
    return token


def checks(project: str, region: str, app: str) -> list[tuple[str, str, list[str]]]:
    """Every resource the release touches: (label, testIamPermissions URL, permissions the deployer needs)."""
    run = f"https://run.googleapis.com/v2/projects/{project}/locations/{region}"
    registry = f"https://artifactregistry.googleapis.com/v1/projects/{project}/locations/{region}"
    found: list[tuple[str, str, list[str]]] = [
        (
            project,
            f"https://cloudresourcemanager.googleapis.com/v1/projects/{project}:testIamPermissions",
            PROJECT_PERMISSIONS,
        ),
        (f"{app}-api", f"{run}/services/{app}-api:testIamPermissions", SERVICE_PERMISSIONS),
    ]
    for job in ("migrate", "worker", "admin"):
        permissions = JOB_PERMISSIONS + (MIGRATE_JOB_PERMISSIONS if job == "migrate" else [])
        found.append((f"{app}-{job}", f"{run}/jobs/{app}-{job}:testIamPermissions", permissions))
    found.append(
        (f"{app}-images", f"{registry}/repositories/{app}-images:testIamPermissions", REPOSITORY_PERMISSIONS)
    )
    for account in ("api", "worker", "migrator"):
        email = f"{app}-{account}@{project}.iam.gserviceaccount.com"
        url = f"https://iam.googleapis.com/v1/projects/{project}/serviceAccounts/{email}:testIamPermissions"
        found.append((email, url, ["iam.serviceAccounts.actAs"]))
    return found


def check(token: str, url: str, permissions: list[str], label: str) -> list[str]:
    """One line per missing permission, or one line if the check itself failed."""
    request = urllib.request.Request(
        url,
        data=json.dumps({"permissions": permissions}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            granted = set(json.load(response).get("permissions", []))
    except urllib.error.HTTPError as error:
        try:
            detail = json.load(error).get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            detail = ""
        return [f"{label}: permission check returned HTTP {error.code}: {detail}"]
    except (urllib.error.URLError, TimeoutError) as error:
        return [f"{label}: permission check failed: {getattr(error, 'reason', error)}"]
    return [f"{label}: {permission}" for permission in permissions if permission not in granted]


def report(problems: list[str]) -> None:
    message = "Deployment blocked; missing permissions:\n" + "\n".join(problems)
    hint = (
        "A project owner restores the grants with infra/10-project.sh and infra/50-first-deploy.sh "
        "(11-iam-and-infra.md)."
    )
    print(f"{message}\n{hint}")
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as summary:
        summary.write(f"### Permission preflight failed\n\n```\n{message}\n```\n\n{hint}\n")


def main() -> int:
    settings = read_settings()
    if settings is None:
        return 2
    project, region, app = settings
    try:
        token = access_token()
    except (OSError, subprocess.CalledProcessError):
        print("::error::Could not get an access token from gcloud; did the Google authentication step run?")
        return 1
    problems: list[str] = []
    for label, url, permissions in checks(project, region, app):
        problems.extend(check(token, url, permissions, label))
    if problems:
        report(problems)
        return 1
    print("Required deployment permissions verified. No IAM changes made.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

**File: `scripts/test_deploy_permissions.py`**

```python
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

import check_deploy_permissions as preflight

SETTINGS = {"GCP_PROJECT_ID": "test-project", "GCP_REGION": "us-west1", "APP_SLUG": "testapp"}
TOKEN = "temporary-test-token"


@dataclass
class Outcome:
    code: int
    output: str
    summary: str
    calls: list[tuple[str, list[str]]] = field(default_factory=list)


class PreflightTests(unittest.TestCase):
    def run_preflight(self, denied=(), settings=None, fail=None, token_error=None) -> Outcome:
        """Run main() against a fake Google API.

        denied: (URL fragment, permission) pairs the fake refuses to grant.
        fail: a function (url) -> exception to raise instead of answering.
        token_error: raised by the fake `gcloud auth print-access-token`.
        """
        calls: list[tuple[str, list[str]]] = []

        def respond(request, timeout):
            url = request.full_url
            permissions = json.loads(request.data)["permissions"]
            calls.append((url, permissions))
            if fail is not None:
                raise fail(url)
            if "run.googleapis.com" in url and "run.operations.get" in permissions:
                body = b'{"error":{"message":"run.operations.get is not valid for this resource."}}'
                raise urllib.error.HTTPError(url, 400, "Bad Request", {}, io.BytesIO(body))
            granted = [
                p
                for p in permissions
                if not any(fragment in url and p == permission for fragment, permission in denied)
            ]
            if "cloudresourcemanager" in url:
                # Project-level grants deliberately contain no Cloud Run permission.
                granted = [p for p in granted if not p.startswith("run.")]
            return contextlib.closing(io.BytesIO(json.dumps({"permissions": granted}).encode()))

        with tempfile.TemporaryDirectory() as folder:
            summary_path = Path(folder) / "summary.md"
            environment = {
                **(SETTINGS if settings is None else settings),
                "GITHUB_STEP_SUMMARY": str(summary_path),
            }
            output = io.StringIO()
            with (
                patch.dict(os.environ, environment, clear=True),
                patch.object(
                    preflight.subprocess, "check_output", return_value=TOKEN + "\n", side_effect=token_error
                ),
                patch.object(preflight.urllib.request, "urlopen", side_effect=respond),
                contextlib.redirect_stdout(output),
            ):
                code = preflight.main()
            summary = summary_path.read_text(encoding="utf-8") if summary_path.exists() else ""
        return Outcome(code, output.getvalue(), summary, calls)

    def test_resource_scoped_grants_are_enough(self):
        result = self.run_preflight()
        self.assertEqual(result.code, 0, result.output)
        cloud_run = [permissions for url, permissions in result.calls if "run.googleapis.com" in url]
        self.assertEqual(len(cloud_run), 4)  # the service and the three jobs
        for permissions in cloud_run:
            self.assertNotIn("run.operations.get", permissions)
            self.assertFalse(any(p.endswith((".create", ".setIamPolicy")) for p in permissions))

    def test_every_missing_permission_blocks_the_release(self):
        cases = [
            ("jobs/testapp-migrate", "run.jobs.run"),
            ("services/testapp-api", "run.services.update"),
            ("jobs/testapp-worker", "run.jobs.update"),
            ("jobs/testapp-admin", "run.jobs.get"),
            ("repositories/testapp-images", "artifactregistry.repositories.uploadArtifacts"),
            ("cloudresourcemanager", "firebasehosting.sites.update"),
            ("serviceAccounts/testapp-migrator@", "iam.serviceAccounts.actAs"),
        ]
        for fragment, permission in cases:
            with self.subTest(resource=fragment, permission=permission):
                result = self.run_preflight(denied=[(fragment, permission)])
                self.assertEqual(result.code, 1)
                self.assertIn(permission, result.output)

    def test_the_report_lists_each_missing_permission_once_and_reaches_the_job_summary(self):
        denied = [("jobs/testapp-migrate", "run.jobs.run"), ("services/testapp-api", "run.services.update")]
        result = self.run_preflight(denied=denied)
        listed = sorted(line for line in result.output.splitlines() if line.startswith("testapp-"))
        self.assertEqual(listed, ["testapp-api: run.services.update", "testapp-migrate: run.jobs.run"])
        self.assertIn("infra/10-project.sh", result.output)
        self.assertIn("Permission preflight failed", result.summary)
        self.assertIn("testapp-migrate: run.jobs.run", result.summary)

    def test_an_api_error_is_reported_with_its_message(self):
        def forbidden(url):
            body = b'{"error":{"message":"The caller does not have permission"}}'
            return urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(body))

        result = self.run_preflight(fail=forbidden)
        self.assertEqual(result.code, 1)
        self.assertIn("HTTP 403: The caller does not have permission", result.output)

    def test_an_error_page_that_is_not_json_is_still_reported(self):
        def bad_gateway(url):
            return urllib.error.HTTPError(url, 502, "Bad Gateway", {}, io.BytesIO(b"<html>oops</html>"))

        result = self.run_preflight(fail=bad_gateway)
        self.assertEqual(result.code, 1)
        self.assertIn("HTTP 502", result.output)

    def test_a_network_failure_is_reported(self):
        result = self.run_preflight(fail=lambda url: urllib.error.URLError("timed out"))
        self.assertEqual(result.code, 1)
        self.assertIn("permission check failed: timed out", result.output)

    def test_the_token_is_masked_first_and_never_printed_again(self):
        for denied in ([], [("services/testapp-api", "run.services.update")]):
            with self.subTest(blocked=bool(denied)):
                result = self.run_preflight(denied=denied)
                self.assertEqual(result.output.splitlines()[0], f"::add-mask::{TOKEN}")
                self.assertEqual(result.output.count(TOKEN), 1)
                self.assertNotIn(TOKEN, result.summary)

    def test_a_failed_login_is_reported_before_any_request(self):
        result = self.run_preflight(token_error=subprocess.CalledProcessError(1, "gcloud"))
        self.assertEqual(result.code, 1)
        self.assertIn("access token", result.output)
        self.assertEqual(result.calls, [])

    def test_missing_or_malformed_settings_are_refused_before_any_request(self):
        for settings in (
            {"GCP_PROJECT_ID": "test-project", "GCP_REGION": "us-west1"},
            {**SETTINGS, "APP_SLUG": "Bad_Slug"},
            {**SETTINGS, "GCP_REGION": "https://evil.example/"},
        ):
            with self.subTest(settings=sorted(settings)):
                result = self.run_preflight(settings=settings)
                self.assertEqual(result.code, 2)
                self.assertEqual(result.calls, [])


if __name__ == "__main__":
    unittest.main()
```

Run the scripts' tests with `python3 -m unittest discover -s scripts -v` from the repository root (the directory is put
on the import path, which the plain file name `check_deploy_permissions` relies on). They need no network and no
credentials: Google's API and `gcloud` are replaced by fakes, and the fake answers HTTP 400 if anyone ever asks
Cloud Run for `run.operations.get`, which is what a regression to the reference script's mistake would look like.

**File: `scripts/test_workflow_policy.py`**

```python
"""Static policy checks for .github/workflows (12-cicd.md, CI-3 to CI-5). Standard library only.

Workflow files are read as plain text, so these checks are line based. They guard the few rules whose
violation is a security hole; actionlint checks the YAML itself.
"""

import re
import unittest
from pathlib import Path

WORKFLOW_DIR = Path(__file__).resolve().parents[1] / ".github" / "workflows"
PINNED_ACTION = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}")
USES_LINE = re.compile(r"^\s*(?:- )?uses:\s*(\S+)\s*(#.*)?$")
RUN_LINE = re.compile(r"^(\s*)(- )?run:\s*(.*)$")


def workflows() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(WORKFLOW_DIR.glob("*.y*ml"))}


def run_scripts(text: str) -> list[str]:
    """The body of every `run:` step, written inline or as a block."""
    lines = text.splitlines()
    scripts: list[str] = []
    index = 0
    while index < len(lines):
        match = RUN_LINE.match(lines[index])
        index += 1
        if match is None:
            continue
        key_column = len(match.group(1)) + (2 if match.group(2) else 0)
        body = [match.group(3)]
        if body[0][:1] in ("|", ">"):
            body = []
            while index < len(lines) and (
                not lines[index].strip() or len(lines[index]) - len(lines[index].lstrip()) > key_column
            ):
                body.append(lines[index])
                index += 1
        scripts.append("\n".join(body))
    return scripts


class WorkflowPolicyTests(unittest.TestCase):
    def test_there_is_a_workflow_to_check(self):
        self.assertTrue(workflows(), f"no workflow found in {WORKFLOW_DIR}")

    def test_every_action_is_pinned_to_a_commit_with_a_version_comment(self):
        for name, text in workflows().items():
            for line in text.splitlines():
                match = USES_LINE.match(line)
                if match and not match.group(1).startswith("./"):
                    with self.subTest(workflow=name, action=match.group(1)):
                        self.assertIsNotNone(PINNED_ACTION.fullmatch(match.group(1)), "not a commit SHA")
                        self.assertRegex(match.group(2) or "", r"^# v\d", "no version comment")

    def test_nothing_runs_from_a_trigger_that_exposes_credentials_to_forks(self):
        for name, text in workflows().items():
            code = "\n".join(line.split(" #")[0] for line in text.splitlines())
            with self.subTest(workflow=name):
                self.assertIsNone(re.search(r"\b(pull_request_target|workflow_run)\b", code))

    def test_the_default_token_is_read_only_and_one_job_at_most_can_request_an_identity_token(self):
        for name, text in workflows().items():
            with self.subTest(workflow=name):
                self.assertRegex(text, r"(?m)^permissions:\n  contents: read\n(?!  )")
                self.assertLessEqual(text.count("id-token: write"), 1)
                if "id-token: write" in text:
                    self.assertIn("github.ref == 'refs/heads/main'", text)

    def test_checkouts_do_not_leave_credentials_in_the_workspace(self):
        for name, text in workflows().items():
            lines = text.splitlines()
            for number, line in enumerate(lines):
                if USES_LINE.match(line) and "actions/checkout@" in line:
                    with self.subTest(workflow=name, line=number + 1):
                        self.assertIn("persist-credentials: false", "\n".join(lines[number + 1 : number + 4]))

    def test_no_expression_is_interpolated_into_a_shell_script(self):
        for name, text in workflows().items():
            for script in run_scripts(text):
                with self.subTest(workflow=name, script=script.strip()[:60]):
                    self.assertNotIn("${{", script, "pass it through env:")

    def test_the_workflows_use_no_secrets(self):
        for name, text in workflows().items():
            with self.subTest(workflow=name):
                self.assertIsNone(re.search(r"secrets\.(?!GITHUB_TOKEN\b)", text))


if __name__ == "__main__":
    unittest.main()
```

`WorkflowPolicyTests` runs in the same `python3 -m unittest discover -s scripts` step. It reads every workflow in
`.github/workflows/`, including any a future app adds, so a change that weakens CI-3 to CI-5 fails the pull request
that makes it. A deliberate exception (for example a third-party API key kept as a GitHub secret) is made by editing
this test in the same pull request, where a reviewer sees it.

## Workflow notes

- **Triggers.** `paths-ignore` (`**.md`, `docs/**`) is on `push` only, on purpose. A pull request that changes only
  documentation must still report the required `check` status, or branch protection would wait for it forever. `infra/`,
  `scripts/`, `firebase.json` and `backend/migrations/` are not ignored: changing any of them releases. `workflow_dispatch`
  re-runs a release from the Actions tab (after a human repaired a grant, for example); `deploy` runs only when it is
  started on `main`.
- **Shell.** `defaults.run.shell: bash` makes GitHub run every `run:` block as `bash --noprofile --norc -eo pipefail`, so a
  failure anywhere in a pipeline fails the step. Without it `unittest … | tee` would hide a failing test run.
- **Skip guard.** Locally the database tests skip when `TEST_ADMIN_DSN` is unset (TS-8). In CI that would be a green build that
  tested nothing, so the step fails if the log contains `skipped=`. As a consequence no test in the suite may be skipped.
- **Versions.** Python 3.12 and Node 22 match the Dockerfile and `engines`. `postgres:18` matches `DB_VERSION=POSTGRES_18` in
  `infra/config.sh`. Dependabot proposes the Dockerfile base image, pip, npm and action updates, but it cannot see the
  `postgres:18` service image: raise it by hand together with `DB_VERSION`.
- **Browser tests.** `E2E_PYTHON` points Playwright's API test server at the virtual environment the previous step created, so
  the browser suite runs against the same pinned requirements as the container. The report and traces are uploaded only
  when the job fails.
- **Container check.** The image is built and started on port 8090, `/health` must answer, and the migrations must be
  inside the image. A forgotten `COPY backend/migrations` in the Dockerfile would otherwise show up only when the migrate job
  fails in production.
- **The deploy job holds credentials, so it is deliberately plain.** It restores no dependency cache (a poisoned cache could
  otherwise reach code that runs with the deployer's identity), signs in with Workload Identity Federation, so the access it
  obtains is short-lived and tied to this one job, and removes the credentials file when the job ends (`cleanup_credentials`).
- **One image, deployed by digest.** The image is built once, pushed with the commit SHA as its tag, and then referenced by
  digest (`…@sha256:…`) by the API service and all three jobs. A tag can be moved; a digest cannot. The image that `check`
  tested is a separate build of the same commit (`check` has no credentials, so it cannot push); the pinned requirements make
  the two equivalent in practice.
- **Release order.** `deploy.sh release` migrates first, then deploys the API, then the jobs, so new code always meets the
  migrated schema. A failed migration stops the release before anything else changes. The workflow then requires `/health`
  and `/health/db` from the new revision before it builds the frontend. `/health/db` is the only check that proves the API's IAM
  database identity can reach the real instance (`/health` never touches the database).
- **The frontend is built after the API** because it needs the API's URL. `VITE_API_URL` is baked into the bundle, and the
  same URL replaces `__API_ORIGIN__` in the `connect-src` of the Content-Security-Policy in `firebase.json` (in the runner's
  checkout only; nothing is committed). The step fails if the placeholder is missing, because a page whose CSP does not name
  the API could never call it, and `json.tool` confirms the file is still valid JSON. Cookie mode removes this step
  (`05-auth-spec.md`, D4).
- **Live smoke test.** After Hosting is deployed, Playwright runs only `smoke.spec.ts` against the real site: the home page,
  the deep-link rewrite, the security headers and one call to the API. It creates no account and reads nothing from the
  database.
- **Concurrency.** Releases of `main` run one at a time and are never cancelled half way. GitHub keeps one pending run per
  group, so when several commits land during a release only the newest waits: the last commit always deploys, an
  intermediate one may never. Runs for the same pull request cancel each other.
- **Summary.** The job summary lists the commit, the image digest and the URLs. When a step fails it points to the next
  section.

## GitHub settings (a human, once per repository)

| Where | Setting | Why |
|-------|---------|-----|
| Settings → Rules (or Branches) | Protect `main`: require a pull request, one approval, the status check **`check`** (branch up to date), no force pushes, no deletion, no bypass | The only gate between a typo and production. Push access to `main` is production admin (`11-iam-and-infra.md`, residual risks). |
| Same | Require review from Code Owners, with a `.github/CODEOWNERS` file (below) | Changes to the pipeline, the infrastructure scripts and migrations get a second pair of eyes. |
| Settings → Actions → General | Workflow permissions: **read repository contents and packages**. Leave "Allow GitHub Actions to create and approve pull requests" off. | CI-4. The workflow declares its own permissions; this is the default for any workflow added later. |
| Same | **Require actions to be pinned to a full-length commit SHA** | CI-3 as a platform control; also covers workflows added later. |
| Same | Fork pull request workflows: require approval for all outside collaborators | A fork's `check` run executes its code on your runner minutes. It never gets credentials, but it should not start unattended. |
| Settings → Secrets and variables → Actions → **Variables** | `WIF_PROVIDER` and `DEPLOYER_SA` (`infra/40-github-wif.sh` sets both) | Public identifiers. The workflow stops with a message if either is empty. There are no secrets. |
| Settings → Code security | Dependabot alerts and security updates on | Version updates come from `.github/dependabot.yml`; its pull requests run `check` like any other. |
| Settings → Environments (optional) | `production`, required reviewers, deployment branch `main`; then add `environment: production` to the `deploy` job | A human approval before each release. The Workload Identity condition does not use the `sub` claim, so nothing changes in Google Cloud. |

```text
# .github/CODEOWNERS (replace @owner with the person or team that approves infrastructure changes)
/.github/              @owner
/infra/                @owner
/scripts/              @owner
/firebase.json         @owner
/midtier/Dockerfile    @owner
/backend/migrations/   @owner
```

## Where a failed release leaves you

Nothing is rolled back automatically: a half-finished release is a state to understand, not to hide.

| Step that failed | What is live afterwards | Recovery |
|------------------|-------------------------|----------|
| `check`, the variables check, authentication, the permission preflight, build, push | Nothing changed; the previous release keeps serving. A pushed image that is never deployed is harmless (cleanup policy, `11-iam-and-infra.md`). | Read the error. For a missing permission a project owner re-runs `infra/10-project.sh` and `infra/50-first-deploy.sh`. Then re-run the workflow (Actions → Run workflow, branch `main`) or push the fix. |
| The migrate job | The old API, worker and admin job keep running (only the migrate job already points at the new image). Each migration commits on its own, so migrations that ran earlier in the same run stay applied, and the failing one rolled back (a failing `.notx.sql` can leave a partial object, `04-backend-postgres.md`). | Read the job log: `gcloud run jobs executions list --job myapp-migrate --region REGION`, or Cloud Logging. Fix forward with a **new** migration. An applied file must never be edited (the runner refuses a changed checksum). |
| The API deploy | New schema, old API, old jobs. | Fix and re-run. This state is why every migration must work with the previous revision. |
| The worker or admin job deploy | New API, one job still on the old image. | Re-run the workflow. |
| `/health` or `/health/db` | The new revision serves traffic but is unhealthy or cannot reach the database. | Move traffic back first (below), then diagnose: the revision's log names the cause. |
| The Hosting deploy | New API, old frontend. | Re-run the workflow. |
| The live smoke test | Everything is deployed; a header, a deep link or the API call is wrong on the real site. | Open the `smoke-test-report` artifact. Roll back or fix forward. |

Because the API goes out before the frontend, **API release N must keep serving frontend N-1** (and browser tabs that
loaded it), and **frontend N must not need API N+1**. Remove an endpoint or a response field only after no served
frontend uses it.

## Rolling back

- **API:** move traffic to an earlier revision, as in `11-iam-and-infra.md`, "Roll back". That moves traffic only; the next
  release returns to the newest revision on its own (`update-traffic --to-latest`), so decide before the next merge whether the
  bad commit is reverted.
- **Jobs:** `bash infra/deploy.sh job worker REGISTRY/PATH@sha256:OLD_DIGEST` (likewise `migrate` and `admin`). Earlier digests
  are in Artifact Registry and in the summaries of earlier runs.
- **Hosting:** Firebase console → Hosting → release history, or revert the commit.
- **Everything at once:** revert the commit on `main`. The pipeline deploys the previous code as a new image; the schema stays
  migrated, which expand/contract allows.
- **Data:** a migration is never undone. Roll forward with a new migration. The last resort is a point-in-time clone of the
  database (`11-iam-and-infra.md`, "Back up and restore").

## Schema changes without downtime (expand/contract)

A release puts the new schema in place before the new API revision exists, and a failed release leaves the schema ahead of
the code until someone repairs it. A rollback does the opposite: old code, new schema. So every migration must work with the
previous release's code (DB-7), and every release's code must work with the schema from before and after its own migration.

| Change | Steps, one release each, in order |
|--------|-----------------------------------|
| New table, nullable column, index on a small table | One release: the migration and the code that uses it. |
| Index on a large table | One release: a `NNN_name.notx.sql` file holding a single `CREATE INDEX CONCURRENTLY IF NOT EXISTS …` (DB-6). A failed concurrent build can leave an `INVALID` index: drop it, then re-run. |
| Make a column `NOT NULL` | 1. Add it nullable; the code writes it on every insert and update. 2. Backfill the old rows (below), then migrate `ADD CONSTRAINT … CHECK (col IS NOT NULL) NOT VALID` and, in a later migration, `VALIDATE CONSTRAINT …`. 3. `SET NOT NULL` (PostgreSQL 12 and later skips the table scan because the validated check proves it), then drop the check. |
| Rename a column or table | 1. Add the new one; write both. 2. Backfill; read the new one. 3. Stop writing the old one. 4. Drop it. |
| Change a column's type | As a rename, with a new column of the new type. |
| Drop a column or table | 1. Stop using it: no `SELECT`, `INSERT` or `RETURNING` mentions it. 2. Drop it. |
| Foreign key, `CHECK` or `UNIQUE` over existing rows | 1. Make the code write only valid data. 2. Add the constraint `NOT VALID` (for `UNIQUE`: `CREATE UNIQUE INDEX CONCURRENTLY` in a `.notx.sql` file, then `ADD CONSTRAINT … USING INDEX`). 3. `VALIDATE CONSTRAINT`. |
| Allow a new value in a `CHECK` list | One release: the migration that widens the list and the code that writes the value. |
| Forbid a value | 1. The code stops writing it. 2. Clean up the old rows. 3. Tighten the `CHECK`. |

Rules for all of them:

- Each file runs in its own transaction with a 10 s `lock_timeout` and a 5 min `statement_timeout`. A migration that cannot get
  its lock fails fast instead of queueing every query behind it; run it again at a quieter moment.
- A merged migration is never edited: the runner stores a SHA-256 checksum and refuses a changed file. To change what a
  migration did, add a new one.
- A backfill is not a migration. Add a task to `TASKS` in `app/jobs/worker.py` that updates one bounded batch per transaction
  and can safely run again (`WHERE new_col IS NULL … LIMIT n`, in a loop). The worker job stops a task after 300 s and never
  retries it, so make the task stop after a fixed amount of work and run it again until it reports zero rows. Its database
  identity is a member of the `_rw` role: it can update data but cannot change the schema.

```bash
# The schedule keeps starting the worker with its default task (purge); this starts one run of another task.
gcloud run jobs execute myapp-worker --region REGION --wait --args "^|^-m|app.jobs.worker|backfill_orders"
```

## Adapting the pipeline

- **Cookie mode (D4, mode B).** Follow the "cookie mode" checklist in `05-auth-spec.md`: delete the step that puts the API origin
  into the CSP and the `VITE_API_URL` variable, drop `E2E_API_URL` from the smoke step, and add the Hosting rewrite to
  `firebase.json`.
- **No "Sign in with Google" (the default, D8).** Leave `GOOGLE_OAUTH_CLIENT_ID` commented out in `infra/prod.env`. The workflow
  passes an empty `VITE_GOOGLE_CLIENT_ID` and the frontend renders no button.
- **A staging environment.** Not standardised (D7). The scripts accept `INFRA_CONFIG` and `INFRA_PROD_ENV`, but this workflow reads
  the fixed files and the Workload Identity condition accepts only `main`. Propose a design to the human instead of improvising.
- **Several apps in one repository.** Keep `pull_request` unfiltered, so the required `check` always reports. To skip releases for
  unrelated changes, replace the push `paths-ignore` with a `paths:` allow-list for that app, and put the slug in the concurrency
  group so two apps can release at the same time.
- **Raising a version.** Change the pieces together: Python (`setup-python`, the Dockerfile base image, `target-version` in
  `ruff.toml`), Node (`setup-node`, `engines` in `package.json`), PostgreSQL (the `postgres:` service image, `DB_VERSION` in
  `infra/config.sh`, the image in `backend/docker-compose.yml`). Dependabot proposes the Dockerfile, pip, npm and action bumps as
  pull requests; it cannot see the `postgres:` service image.
- **The first run.** The Python suite was validated against PostgreSQL 16 (an embedded server), while `check` and Cloud SQL use 18.
  A failure that appears only in the first CI run is most likely that difference. Fix the code or the test; do not lower the
  image version, because production runs 18.

## When something fails

| Symptom | Cause | Fix |
|---------|-------|-----|
| `check` stops at "Validate the infrastructure settings": "still has the sample PROJECT_ID" or "still contains the sample project id" | The project was never renamed | Run `scripts/rename_app.py` (`01-conversion-playbook.md`), then set the remaining values in `infra/config.sh` and `infra/prod.env` by hand. |
| The same step reports another `prod.env:` problem | A setting is missing or unsafe; the message names it | Edit `infra/prod.env` and run `bash infra/deploy.sh validate` locally (it needs no gcloud). |
| "Tests were skipped" | `TEST_ADMIN_DSN` does not reach the PostgreSQL service, or a test is marked skipped | Check the `services:` block and the job-level `TEST_ADMIN_DSN`; remove the skip. |
| Browser tests fail in CI but pass locally | A timing or environment difference | Download the `browser-test-report` artifact (it holds traces) and open it with `npx playwright show-report`. |
| "The repository variables WIF_PROVIDER and DEPLOYER_SA are not set" | `infra/40-github-wif.sh` was never run, or ran against another repository | Run it as a repository administrator (`gh auth login` first). |
| The Google authentication step is rejected | The provider condition does not match: a different repository or owner id (renamed owner, transferred, forked), or a ref other than `main` | Re-run `infra/40-github-wif.sh` from the right repository. The condition is meant to refuse everything else. |
| "Deployment blocked; missing permissions:" and a list | A resource or a grant is missing; every one is listed | A project owner re-runs `infra/10-project.sh` and `infra/50-first-deploy.sh` (both are idempotent), then use **Re-run failed jobs** on the run. |
| `docker push` is denied | The Artifact Registry repository is missing, or the deployer lacks `artifactregistry.writer` on it | The same two scripts. |
| The migrate job fails: "migrations directory not found" | The image has no migrations | The Dockerfile needs `COPY backend/migrations ./migrations`; the container step of `check` catches this first. |
| The migrate job fails: "was modified after it was applied" | An applied migration file was edited | Revert the edit and add a new migration. |
| The migrate job fails: "canceling statement due to lock timeout" | Another session held a lock on the table for over 10 s | Re-run the failed job later. If it recurs, restructure the migration (expand/contract above). |
| `/health/db` answers 503 `database_unavailable` | The API's identity cannot use the database: the IAM database user or its `<app>_rw` membership is missing, IAM authentication is off on the instance, or `INSTANCE_CONNECTION_NAME` or `DB_IAM_USER` is wrong | `bash infra/20-cloud-sql.sh` and `bash infra/30-db-bootstrap.sh` repair users and memberships. The revision's log holds the exact error. Move traffic back meanwhile. |
| The `/health` call is refused with 403 | The service is not public: an organisation policy blocked the `allUsers` grant | Decision D5 in `11-iam-and-infra.md`. |
| "firebase.json has no __API_ORIGIN__ placeholder" | Someone replaced the placeholder with a literal URL, or moved to cookie mode without removing the step | Restore the placeholder, or follow the cookie-mode checklist. |
| `firebase deploy` fails with 403 or "Firebase Hosting API has not been used" | Firebase was not added to the project, or the deployer lacks `firebasehosting.admin` | The human-only steps in `11-iam-and-infra.md`; re-run `infra/10-project.sh`. |
| A smoke test fails on a security header | `firebase.json` headers were edited, or the API origin did not reach the CSP | Compare with `02-frontend.md` and read the report. |
| The smoke test reports a CORS error calling the API | `CORS_ORIGINS` in `infra/prod.env` lacks the site's origin | Add it and merge; every release re-applies the file. |
| GitHub rejects a workflow: an action "must be pinned to a full-length commit SHA" | A `uses:` with a tag was added | Pin it to the commit SHA, with the release in a trailing comment. |
| `test_workflow_policy` fails after a workflow edit | The edit broke a CI-3, CI-4 or CI-5 rule; the failure names it | Fix the workflow. A deliberate exception is made by editing that test in the same pull request, where a reviewer sees it. |
| Several commits merged and only the last was deployed | The concurrency group keeps one pending run (Workflow notes) | Expected. |

## Deliberately not included

An agent should not add these without a decision from the human:

- **Preview channels for pull requests** (`firebase hosting:channel:deploy`): a pull request would need cloud credentials, which CI-5
  forbids.
- **Migrations from the runner:** the runner would need a network path to the database and a database credential. The migrate
  job runs inside Google Cloud as the migrator's IAM identity instead.
- **Automatic rollback and gradual traffic shifting.** The new revision takes all traffic as soon as it is ready. A gated rollout
  (`--no-traffic`, a revision tag, health checks, then `update-traffic`) is a possible extension; the health checks and a one-line
  rollback (`11-iam-and-infra.md`) are the standard.
- **Creating infrastructure or changing IAM** (CI-11), and Docker layer caching in `deploy`: every release builds from a clean
  checkout of the commit.

## Validating changes to the pipeline

An agent cannot run the `deploy` job and must not run it against a real project during a conversion. What it can and must run,
from the repository root, before it hands a change over:

```bash
actionlint                                   # with shellcheck on the PATH, so the run: blocks are checked too
shellcheck infra/*.sh
bash infra/deploy.sh validate                # no gcloud, no network
python3 -m unittest discover -s scripts -v   # the permission preflight and the workflow policy
ruff check --config midtier/ruff.toml scripts
```

`actionlint` is one binary (`go install github.com/rhysd/actionlint/cmd/actionlint@latest`, or a release download). It checks the
shell inside a `run:` block only when `shellcheck` is installed, so confirm that it is. To go further, run a step's `run:` text
under `bash --noprofile --norc -eo pipefail` (the shell GitHub uses) with stand-in `docker`, `gcloud` and `curl` programs first on
the `PATH`; that is how the quoting, the URL pattern and the skip guard were exercised while this standard was written. The real
test of the deploy job is the first push to `main`, then the checks in `13-checklists-and-pitfalls.md`, "Verify after the first
deploy".
