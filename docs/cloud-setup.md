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

The deployment identity currently has **Artifact Registry Reader on the debate-images repository only**. The federation binding permits this specific repository to impersonate that identity. It cannot currently deploy Cloud Run services or Firebase Hosting, read model secrets, change IAM, or administer Cloud SQL.

The connection-check workflow authenticates and reads the image repository metadata. It creates no cloud resources and deploys no application. To rerun it: GitHub **Actions → Check GCP connection → Run workflow**, selecting **main**.

No Google service-account JSON key or model API key is required in GitHub secrets. The project, provider, and service-account identifiers are configuration rather than credentials. Temporary generated credential files are ignored and cleaned up by the authentication action.

## Deployment later

After the application and container build exist, review narrowly scoped deployment permissions and add the actual deployment workflow. Resource-specific roles can be granted once services/jobs exist. Creating new Cloud Run resources can require project-level permissions; review that separately. Restrict permission to attach runtime identities to the specific API and worker service accounts. Do not grant Owner/Editor or provider-secret access to the deployer.

Model API setup is deferred. Keep provider keys in Secret Manager and out of frontend code, commits, and chat. GCP trial credits do not pay for direct OpenAI/Anthropic API usage.

The database has a user-approved $20/month planning allowance, not a hard spending cap. The project also has $25/$40/$50 monthly usage alerts before credits. Application/schema migrations and runtime database access are separate from this GitHub connection.
