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
3. Preserve the health-only API’s public setting established during bootstrap. CORS permits only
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

## Ongoing deployment access

The first deployment passed on October 14, 2026 under explicitly approved temporary project roles expiring at 2:40 AM Pacific. [Actions attempt 2](https://github.com/stanleyhello/multi-agent-debate-room/actions/runs/38535096322/attempts/2) verified the live button and worker completion. The live frontend is https://project-ae205225-2ad4-4410-9fd.web.app and the health endpoint is https://debate-api-z5pkfxoita-uw.a.run.app/health.

Permanent automatic deployment access was explicitly approved and applied on October 14, 2026, as described in [ongoing-deployment-access.md](ongoing-deployment-access.md). Routine deployments update the existing Run resources and preserve API public access; they do not require project-wide Run creation or service IAM administration. The worker stays private.

References: [Cloud Run IAM roles](https://docs.cloud.google.com/run/docs/reference/iam/roles), [Firebase CLI role requirements](https://firebase.google.com/docs/projects/iam/roles-predefined-product).
