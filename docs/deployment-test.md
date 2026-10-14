# Deployment test app

This app tests Firebase Hosting, a FastAPI Cloud Run service, and a Cloud Run Job.
It has no login, model calls, database access, or debate implementation.

## Local checks

Use Node 22.12+ and Python 3.12+.

```sh
npm ci --prefix frontend
npm run build --prefix frontend
cd frontend
npx playwright install chromium
npm test
cd ..
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
cd backend
../.venv/bin/python -m unittest -v
../.venv/bin/python worker.py
../.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8080
```

The browser tests intercept `/health` locally to check success and failure states.
The backend checks exercise real health and CORS responses locally. Deployment
verification uses the real Firebase origin and API with no mocks.

## Deployment and verification

The README requires a feature branch and teammate-reviewed PR. PR checks build the
frontend, test the browser and backend, build both Dockerfiles, check that the API
honors a nondefault PORT, and run the worker container. PRs receive no GCP token.

After review and merge to main, `Deploy main` uses the existing GitHub federation
and temporary credentials to:

1. Check deployment permissions without changing IAM.
2. Push immutable container images to `debate-images` and deploy `debate-api` and
   `debate-worker` using their existing runtime service accounts.
3. Make the health-only API public with `--no-invoker-iam-check`. CORS permits only
   `https://project-ae205225-2ad4-4410-9fd.web.app` and
   `https://project-ae205225-2ad4-4410-9fd.firebaseapp.com`.
4. Read `debate-api`'s actual URL and build the frontend with `VITE_API_URL`.
5. Deploy to the existing Firebase site, open it in Chromium, click the connection
   button, and require the actual `/health` response and visible success state.
6. Explicitly execute the private worker once with `gcloud run jobs execute --wait`.
   There is no scheduler. Each successful main deployment executes one smoke job.

The workflow summary records verified URLs only after all steps pass. A pushed
commit or passing PR check does not mean deployment succeeded.

Frontend target: https://project-ae205225-2ad4-4410-9fd.web.app

The API URL comes from `gcloud run services describe debate-api`, never a guess.

## Permission blocker and administrator action

`docs/cloud-setup.md` records that automatic approval review rejected the previous
project-wide deployment-role grants. This implementation does not reattempt them,
create keys, or change federation restrictions.

An authorized project administrator must review and supply the missing deployment
access for `debate-deployer@project-ae205225-2ad4-4410-9fd.iam.gserviceaccount.com`:

- Cloud Run deployment permissions, including `run.services.create`,
  `run.services.get`, `run.services.update`, `run.jobs.create`, `run.jobs.get`,
  `run.jobs.update`, and `run.operations.get`. Initial creation needs project scope;
  after creation, prefer grants scoped to these two resources.
- `run.services.setIamPolicy` on `debate-api` for the authorized public health API.
  Cloud Run Developer alone does not provide this permission. An administrator can
  configure public access themselves and adjust the deployment command/preflight
  to preserve it, or provide this permission on the API service.
- `run.jobs.run`, `run.executions.get`, and `run.executions.list` on the worker for
  its explicit smoke execution and completion check.
- Firebase Hosting Admin (`roles/firebasehosting.admin`), Service Usage Consumer
  (`roles/serviceusage.serviceUsageConsumer`), and API Keys Viewer
  (`roles/serviceusage.apiKeysViewer`) for Firebase CLI deployment. The workflow
  does not print or commit API keys.

Keep the existing Artifact Registry repository grants and runtime-service-account
`iam.serviceAccounts.actAs` grants. Do not grant public access to the worker,
Owner/Editor, model secrets, SQL access, or deployer IAM administration.

The read-only preflight lists missing permissions in the failed workflow summary.
It cannot run on this feature branch because the existing federation allows only
main push/workflow_dispatch events. Merge after teammate review, then inspect that
preflight; resolve administrator permissions through the approved process and
rerun `Deploy main` on main. Do not bypass the previous rejection.

References: [Cloud Run public access](https://docs.cloud.google.com/run/docs/authenticating/public),
[Cloud Run permissions](https://docs.cloud.google.com/run/docs/reference/iam/permissions),
[Firebase CLI role requirements](https://firebase.google.com/docs/projects/iam/roles-predefined-product).
