# Google Cloud connection

Project: `project-ae205225-2ad4-4410-9fd` (Multi Agent Debate Room)  
Region: `us-west1` (Oregon)  
Cloud SQL instance: `debate-db`  
Instance connection name: `project-ae205225-2ad4-4410-9fd:us-west1:debate-db`  
Firebase Hosting site: `project-ae205225-2ad4-4410-9fd`  
Artifact Registry repository: `us-west1-docker.pkg.dev/project-ae205225-2ad4-4410-9fd/debate-images`

## GitHub authentication

The workflow `.github/workflows/gcp-connection.yml` uses Workload Identity Federation to impersonate `debate-deployer@project-ae205225-2ad4-4410-9fd.iam.gserviceaccount.com` with temporary credentials.

Provider: `projects/199020786503/locations/global/workloadIdentityPools/debate-github/providers/github`.

Google verifies all of these token claims:
- Repository ID: `1413821317`.
- Repository owner ID: `161997929`.
- Branch: `refs/heads/main`.
- Event: `push` or `workflow_dispatch`.

Pull request events, other branches, other repositories, and other owners are rejected. Numeric IDs avoid name-reuse risks. Do not introduce a `pull_request_target` deployment trigger.

## Deployment access

The deployment identity has Artifact Registry Reader/Writer on `debate-images` and Service Account User on the two runtime accounts. GitHub authentication uses temporary Workload Identity Federation credentials restricted to this repository and main push/manual events. There are no service-account keys.

The deployment test was verified on October 14, 2026: [workflow run, attempt 2](https://github.com/stanleyhello/multi-agent-debate-room/actions/runs/38535096322/attempts/2), live frontend/API button, and worker execution `debate-worker-xzzm2` with exit code 0. Bootstrap access used explicitly approved project roles with an expiry of `2026-10-14T09:40:00Z` (2:40 AM Pacific). That temporary grant does not enable deployments after its expiry.

For ongoing automatic deployments, the explicitly approved permanent grants are Cloud Run Developer on `debate-api` and `debate-worker` individually, plus Firebase Hosting Admin, Service Usage Consumer, and API Keys Viewer on this project. GCP confirmed all five permanent grants on October 14, 2026. See [ongoing-deployment-access.md](ongoing-deployment-access.md) for exact scopes and commands. The resource and runtime account grants stay scoped; no permanent project-wide Cloud Run Admin/Developer is needed.

## Automatic deployment workflow

`.github/workflows/deploy.yml` runs on every push/merge into main and supports manual runs on main. Pull requests run application and container checks without GCP credentials; deployments run only on main.

The deployment-test implementation contains a React frontend under `frontend/`, a health-only FastAPI service under `backend/`, and a worker that logs one message and exits. See [deployment-test.md](deployment-test.md) for local checks, deployment verification, and the precise remaining administrator actions.

The workflow checks permissions before cloud mutations. It builds immutable container digests, deploys using the existing API and worker service accounts, and preserves the health API’s existing public-access configuration. CORS allows only the two Firebase frontend domains. The API was made public during approved bootstrap. Routine deployments omit public-access flags and do not need permission to change IAM.

The workflow reads the actual deployed API URL before building the frontend, verifies the deployed button in Chromium, and explicitly executes the private worker once with a 60-second timeout, one task, and zero retries. It creates no scheduler or database/model integration. Successful deployment is recorded only after browser verification and worker completion. Ongoing deployments after the bootstrap grant expires use these permanent grants and the reviewed workflow update in PR #60.

## Permission review

Automatic approval review previously rejected permanent project-wide deployment grants while the repository connection was being set up. Those rejected grants were not applied. The revised ongoing setup uses existing-resource Cloud Run grants. Firebase’s documented Hosting/CLI roles remain project-scoped and were explicitly approved for that scope on October 14, 2026. No Owner/Editor, project IAM administration, model-secret access, SQL administration, or downloadable keys are requested.

Model API setup is deferred. Keep provider keys in Secret Manager and out of frontend code, commits, and chat. GCP trial credits do not pay for direct OpenAI/Anthropic API usage.

The database has a user-approved $20/month planning allowance, not a hard spending cap. The project also has $25/$40/$50 monthly usage alerts before credits. Application/schema migrations and runtime database access are separate from this GitHub connection.
