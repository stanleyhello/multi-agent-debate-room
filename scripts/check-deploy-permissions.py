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
        try:
            detail = json.load(error).get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            detail = ""
        missing.append(f"{label}: permission check returned HTTP {error.code}: {detail}")
        return
    for permission in permissions:
        if permission not in granted:
            missing.append(f"{label}: {permission}")


check(
    f"https://cloudresourcemanager.googleapis.com/v1/projects/{project}:testIamPermissions",
    ["serviceusage.services.use", "serviceusage.services.get", "resourcemanager.projects.get",
     "firebase.projects.get", "firebasehosting.sites.get", "firebasehosting.sites.update",
     "apikeys.keys.list", "apikeys.keys.get"],
    project,
)
for kind, name, permissions in [
    ("services", "debate-api", ["run.services.get", "run.services.update"]),
    ("jobs", "debate-worker", ["run.jobs.get", "run.jobs.update", "run.jobs.run", "run.executions.get", "run.executions.list"]),
]:
    resource_url = f"https://run.googleapis.com/v2/projects/{project}/locations/{region}/{kind}/{name}"
    # These resources already exist. Ongoing deploys require scoped update access,
    # not project-wide resource creation or permission to change service IAM.
    # run.operations.get is invalid in service/job testIamPermissions requests;
    # deployment and execution waits verify status access on their actual resources.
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
