"""Read-only IAM preflight using the workflow's temporary gcloud credentials."""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

project = os.environ["GCP_PROJECT_ID"]
region = os.environ["GCP_REGION"]
token = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
print(f"::add-mask::{token}")
missing = []


def check(url, permissions, label):
    request = urllib.request.Request(
        url,
        data=json.dumps({"permissions": permissions}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            granted = set(json.load(response).get("permissions", []))
    except urllib.error.HTTPError as error:
        missing.append(f"{label}: permission check returned HTTP {error.code}")
        return
    for permission in permissions:
        if permission not in granted:
            missing.append(f"{label}: {permission}")


check(
    f"https://cloudresourcemanager.googleapis.com/v1/projects/{project}:testIamPermissions",
    ["serviceusage.services.use", "serviceusage.services.get", "resourcemanager.projects.get",
     "firebase.projects.get", "firebasehosting.sites.get", "firebasehosting.sites.update",
     "apikeys.keys.list", "apikeys.keys.get", "run.operations.get"],
    project,
)
for kind, name, permissions in [
    ("services", "debate-api", ["run.services.get", "run.services.update", "run.services.setIamPolicy"]),
    ("jobs", "debate-worker", ["run.jobs.get", "run.jobs.update", "run.jobs.run", "run.executions.get", "run.executions.list"]),
]:
    resource_url = f"https://run.googleapis.com/v2/projects/{project}/locations/{region}/{kind}/{name}"
    request = urllib.request.Request(resource_url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=30):
            pass
    except urllib.error.HTTPError as error:
        if error.code in (403, 404):
            # No resource access yet: require initial deployment permissions at project scope.
            check(
                f"https://cloudresourcemanager.googleapis.com/v1/projects/{project}:testIamPermissions",
                [f"run.{kind}.create", *permissions], name,
            )
        else:
            raise
    else:
        check(resource_url + ":testIamPermissions", permissions, name)
check(
    f"https://artifactregistry.googleapis.com/v1/projects/{project}/locations/{region}/repositories/debate-images:testIamPermissions",
    ["artifactregistry.repositories.downloadArtifacts", "artifactregistry.repositories.uploadArtifacts"],
    "debate-images",
)
for name in ("debate-api", "debate-worker"):
    check(
        f"https://iam.googleapis.com/v1/projects/{project}/serviceAccounts/{name}@{project}.iam.gserviceaccount.com:testIamPermissions",
        ["iam.serviceAccounts.actAs"], name,
    )
if missing:
    message = "Deployment blocked; missing permissions:\n" + "\n".join(missing)
    print(message)
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a") as summary:
        summary.write("### Permission preflight failed\n\n```\n" + message + "\n```\n")
    sys.exit(1)
print("Required deployment permissions verified. No IAM changes made.")
