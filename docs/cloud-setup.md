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

`.github/workflows/deploy.yml` runs on every push/merge into main and supports manual runs on main. Pull requests run application and container checks without GCP credentials; deployments run only on main.

The deployment-test implementation contains a React frontend under `frontend/`, a health-only FastAPI service under `backend/`, and a worker that logs one message and exits. See [deployment-test.md](deployment-test.md) for local checks, deployment verification, and the precise remaining administrator actions.

The workflow checks permissions before cloud mutations. It builds immutable container digests, deploys using the existing API and worker service accounts, and publishes only the health API with `--no-invoker-iam-check`. CORS allows only the two Firebase frontend domains. API service public-access configuration additionally requires `run.services.setIamPolicy`; the earlier Cloud Run Developer proposal alone is insufficient.

The workflow reads the actual deployed API URL before building the frontend, verifies the deployed button in Chromium, and explicitly executes the private worker once with a 60-second timeout, one task, and zero retries. It creates no scheduler or database/model integration. Successful deployment is recorded only after browser verification and worker completion. Deployment remains blocked until the required permissions are supplied through the approved process.

## Remaining permission approval

Automatic approval review rejected project-wide deployment permissions even after the general deployment approval. The rejected grants were not applied. To create new Cloud Run services/jobs and deploy through the Firebase CLI, the proposed project roles for debate-deployer are:
- Cloud Run Developer (roles/run.developer)
- Firebase Hosting Admin (roles/firebasehosting.admin)
- Service Usage Consumer (roles/serviceusage.serviceUsageConsumer)
- API Keys Viewer (roles/serviceusage.apiKeysViewer), required by Firebase CLI

These project roles can modify any Cloud Run/Hosting resources in this project and view its Google API keys. They do not grant Secret Manager access, billing administration, Cloud SQL administration, or IAM policy administration. Prefer resource-scoped Cloud Run grants after the initial services/jobs exist.

## Deployment implementation

After the application and container build exist, review narrowly scoped deployment permissions and add the actual deployment workflow. Resource-specific roles can be granted once services/jobs exist. Creating new Cloud Run resources can require project-level permissions; review that separately. Restrict permission to attach runtime identities to the specific API and worker service accounts. Do not grant Owner/Editor or provider-secret access to the deployer.

Model API setup is deferred. Keep provider keys in Secret Manager and out of frontend code, commits, and chat. GCP trial credits do not pay for direct OpenAI/Anthropic API usage.

The database has a user-approved $20/month planning allowance, not a hard spending cap. The project also has $25/$40/$50 monthly usage alerts before credits. Application/schema migrations and runtime database access are separate from this GitHub connection.
