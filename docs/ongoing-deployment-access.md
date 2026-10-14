# Ongoing automatic deployments

Merges/pushes to main trigger the existing deployment workflow. Ongoing IAM grants
allow its dedicated `debate-deployer` account to deploy; each run still obtains
short-lived Workload Identity Federation credentials. This is the recommended
[pipeline authentication pattern](https://docs.cloud.google.com/iam/docs/best-practices-for-using-service-accounts-in-deployment-pipelines).
No service-account key or widened GitHub federation trust is needed.

## Permanent grants (approved and applied October 14, 2026)

Principal: `debate-deployer@project-ae205225-2ad4-4410-9fd.iam.gserviceaccount.com`.

| Scope | Permanent role | Purpose |
| --- | --- | --- |
| Cloud Run service `debate-api`, us-west1 | `roles/run.developer` | Update the existing API and read deployment status |
| Cloud Run job `debate-worker`, us-west1 | `roles/run.developer` | Update/execute the existing worker and read completion status |
| Project `project-ae205225-2ad4-4410-9fd` | `roles/firebasehosting.admin` | Publish the frontend; permits changes to any Hosting site in this project |
| Same project | `roles/serviceusage.serviceUsageConsumer` | Inspect/consume enabled services and quota |
| Same project | `roles/serviceusage.apiKeysViewer` | Firebase CLI required API-key reads; permits get/list of Google API keys |

Keep existing Artifact Registry repository grants and Service Account User grants
on only the two runtime identities. Cloud Run Developer grants are resource-scoped,
not project-scoped. Firebase Hosting custom roles are unsupported per
[Firebase IAM documentation](https://firebase.google.com/docs/projects/iam/permissions).
The [Firebase role guide](https://firebase.google.com/docs/projects/iam/roles-predefined-product)
requires API Keys Viewer for the CLI.

A deployer able to update app code can change app behavior and run code with the
runtime identities. No additional runtime access to model secrets or SQL is part
of this change. The worker is private, and the API's existing public health access
is preserved without granting the deployer service IAM administration.

## Applied administrator actions

The user explicitly approved these permanent roles/scopes, and GCP confirmed all
five grants on October 14, 2026. These administrator commands document the setup;
GitHub Actions does not run them.

```sh
gcloud run services add-iam-policy-binding debate-api \
  --region=us-west1 --project=project-ae205225-2ad4-4410-9fd \
  --member=serviceAccount:debate-deployer@project-ae205225-2ad4-4410-9fd.iam.gserviceaccount.com \
  --role=roles/run.developer --condition=None --quiet

gcloud run jobs add-iam-policy-binding debate-worker \
  --region=us-west1 --project=project-ae205225-2ad4-4410-9fd \
  --member=serviceAccount:debate-deployer@project-ae205225-2ad4-4410-9fd.iam.gserviceaccount.com \
  --role=roles/run.developer --quiet

for deployment_role in roles/firebasehosting.admin roles/serviceusage.serviceUsageConsumer roles/serviceusage.apiKeysViewer; do
  gcloud projects add-iam-policy-binding project-ae205225-2ad4-4410-9fd \
    --member=serviceAccount:debate-deployer@project-ae205225-2ad4-4410-9fd.iam.gserviceaccount.com \
    --role="$deployment_role" --condition=None --quiet || break
done
```

The approved bootstrap grants expire automatically at `2026-10-14T09:40:00Z`.
Do not remove their expiry or turn project-wide Cloud Run Admin into a permanent
role. Verify the permanent setup after that expiry, or remove only those exact
bootstrap bindings once the new grants are present, then rerun `Deploy main`.
The modified workflow's preflight checks Run permissions on the existing service
and job. It does not demand project-wide Run permissions or silently recreate
missing infrastructure. A missing resource requires a separate bootstrap.

The workflow change requires a teammate-reviewed PR merge under the README rules.
Do not claim ongoing deployment is verified until a main workflow run succeeds
with the bootstrap roles expired or removed.
