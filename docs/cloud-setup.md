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

## Current permissions

The deployment identity currently has **Artifact Registry Reader and Writer on the debate-images repository only**, and **Service Account User on the debate-api and debate-worker service accounts only**. The federation binding permits this specific repository to impersonate that identity. It cannot currently deploy Cloud Run services or Firebase Hosting, read model secrets, change IAM, or administer Cloud SQL.

The connection-check workflow authenticates and reads the image repository metadata. It creates no cloud resources and deploys no application. To rerun it: GitHub **Actions → Check GCP connection → Run workflow**, selecting **main**.

No Google service-account JSON key or model API key is required in GitHub secrets. The project, provider, and service-account identifiers are configuration rather than credentials. Temporary generated credential files are ignored and cleaned up by the authentication action.

## Automatic deployment workflow

`.github/workflows/deploy.yml` runs on every push/merge into main and supports manual runs on main. It does not run deployments for feature branches or pull requests.

Components are enabled by these repository conventions:
- Frontend: `frontend/package.json` + `frontend/package-lock.json`; `npm run build` must produce `frontend/dist/index.html`. Optional lint/typecheck scripts run if defined.
- API: `backend/Dockerfile`, built with `backend/` as its build context. The container must bind to Cloud Run's PORT on 0.0.0.0.
- Worker: `backend/Dockerfile.worker`, built with `backend/` as its build context. Its entrypoint must perform bounded durable job processing and exit.

Missing components are skipped with a readiness summary. The current repository has no application build files, so nothing is deployed yet. The workflow is installed, but deployment is **blocked pending the project roles below**.

API deployments use the debate-api service account, scale to zero, and are limited to one instance. New services remain private by default; this workflow does not grant public invocation or change IAM. Worker deployments update a Cloud Run Job with one task, zero platform retries, and a 30-minute timeout; the workflow does not execute the job or configure a scheduler. Containers use immutable image digests.

Configure runtime database connectivity, application secrets, migrations, health checks, tests, and public API access with the actual application implementation. No provider secrets are injected by this workflow.

## Remaining permission approval

Automatic approval review rejected project-wide deployment permissions even after the general deployment approval. The rejected grants were not applied. To create new Cloud Run services/jobs and deploy through the Firebase CLI, the proposed project roles for debate-deployer are:
- Cloud Run Developer (roles/run.developer)
- Firebase Hosting Admin (roles/firebasehosting.admin)
- Service Usage Consumer (roles/serviceusage.serviceUsageConsumer)
- API Keys Viewer (roles/serviceusage.apiKeysViewer), required by Firebase CLI

These project roles can modify any Cloud Run/Hosting resources in this project and inspect its Google API-key metadata. They do not grant Secret Manager access, billing administration, Cloud SQL administration, or IAM policy administration. Prefer resource-scoped Cloud Run grants after the initial services/jobs exist.

## Deployment implementation

After the application and container build exist, review narrowly scoped deployment permissions and add the actual deployment workflow. Resource-specific roles can be granted once services/jobs exist. Creating new Cloud Run resources can require project-level permissions; review that separately. Restrict permission to attach runtime identities to the specific API and worker service accounts. Do not grant Owner/Editor or provider-secret access to the deployer.

Model API setup is deferred. Keep provider keys in Secret Manager and out of frontend code, commits, and chat. GCP trial credits do not pay for direct OpenAI/Anthropic API usage.

The database has a user-approved $20/month planning allowance, not a hard spending cap. The project also has $25/$40/$50 monthly usage alerts before credits. Application/schema migrations and runtime database access are separate from this GitHub connection.
