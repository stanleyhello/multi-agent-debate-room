# 11 — Google IAM and infrastructure

Normative for every app. This document turns an empty GCP project into the standard environment: Cloud Run
(service + jobs), Cloud SQL for PostgreSQL, Artifact Registry, Secret Manager, Cloud Scheduler, Firebase Hosting
and the GitHub → GCP trust that deploys it all. Everything is created by **idempotent bash scripts in `infra/`**
so an environment can be rebuilt, reviewed and re-run. The sample slug is `myapp` and the sample project is
`my-gcp-project` (see `README.md`, "Rename procedure").

> **Who runs what.** The coding agent *writes* these files and tests them against a stub `gcloud` (see `13-checklists-and-pitfalls.md`).
> A **human with project Owner rights runs the scripts** (steps 10–60) from their own workstation or Cloud Shell. The agent must
> never ask for, paste, store or print a credential, and must stop and hand over at each numbered step.

## The two permission planes

| Plane | Decides | Where it lives | Identities |
|-------|---------|----------------|------------|
| **Google IAM** (platform) | Who or what may deploy, run jobs, read logs, reach the database instance, read secrets. | IAM policies on the project and on individual resources. | Humans, GitHub Actions (federated), the five service accounts. |
| **Application** (users) | What a signed-in person may do inside the app. | Postgres `auth.*` tables, enforced by the FastAPI auth module (`05-auth-spec.md`). | End users: e-mail + password, optionally "Sign in with Google" (which only *authenticates* a person; it never grants cloud access). |
| **Bridge: IAM database authentication** | What each workload may do *inside* Postgres. | Cloud SQL IAM database users, each a member of one NOLOGIN role (`04-backend-postgres.md`). | `<app>-api`, `<app>-worker` → `<app>_rw`; `<app>-migrator` → `<app>_owner`. |

A compromised API container can therefore neither change the schema (it is not the owner) nor be reached with a stolen
database password (there is none). An analyst added later is an IAM database user in `<app>_ro`, which cannot see `auth.*`.

## Requirements

| ID | Requirement |
|----|-------------|
| IN-1 | Every cloud resource is created by an idempotent script in `infra/` (`10` … `60`). The only manual steps are listed under "Human-only steps". Scripts never print, log or store a secret, and they show the account, project and region and ask for confirmation before changing anything. |
| IN-2 | One service account per workload: `deployer`, `api`, `worker`, `migrator`, `scheduler`. Never the default compute service account. **No service-account keys, ever.** |
| IN-3 | GitHub Actions authenticates through Workload Identity Federation pinned to the repository id, the owner id, `refs/heads/main` and the `push` / `workflow_dispatch` events. Pull requests receive no cloud credentials. Workflows never use `pull_request_target`. |
| IN-4 | The deployer has resource-scoped roles only: `run.developer` on the one service and the three jobs, `artifactregistry.writer` on the one repository, `iam.serviceAccountUser` on the three runtime service accounts, plus the Firebase Hosting and Service Usage roles the Firebase CLI needs. No project-wide Cloud Run, Cloud SQL or Secret Manager role. |
| IN-5 | Runtime identities reach Postgres with IAM database authentication. The `postgres` password exists only while the bootstrap script runs and is then rotated to a value nobody sees. |
| IN-6 | Non-secret settings live in `infra/prod.env`; every deploy **replaces** the plain environment variables with exactly that file (`--set-env-vars`), so removing a line removes the variable and console edits do not survive. Secrets live in Secret Manager, are attached once by an admin and referenced **by version**; deploys leave them attached. Never put a secret in `prod.env`, the repo, the image or a GitHub secret. |
| IN-7 | CI and the first manual deployment run the same `infra/deploy.sh`: one definition of how the service and jobs are configured. |
| IN-8 | Each release runs the migration as the Cloud Run job `<app>-migrate` (migrator identity) **before** the new API revision is deployed. A failed migration stops the release and leaves the old revision serving. |
| IN-9 | The Cloud SQL instance has deletion protection, automated backups with point-in-time recovery, `ENCRYPTED_ONLY`, no authorized networks, and IAM database authentication enabled. |
| IN-10 | The scheduler identity may run the `<app>-worker` job and nothing else. Administrator creation is a different job (`<app>-admin`) that the scheduler cannot start. |
| IN-11 | A billing budget with alerts exists before the first public deployment (human step). |
| IN-12 | The API is public at the network layer (`allUsers` has `run.invoker`); all access control is inside the application. |

## Resource names

Everything derives from the slug `<app>` and the project id; `infra/lib.sh` computes the names so no script repeats them.

| Resource | Name | Created by |
|----------|------|------------|
| Cloud Run service | `<app>-api` | `50`, then every CI deploy |
| Cloud Run jobs | `<app>-migrate`, `<app>-worker`, `<app>-admin` | `50`, then every CI deploy |
| Artifact Registry repository | `<app>-images` (image `<region>-docker.pkg.dev/<project>/<app>-images/<app>-api`) | `10` |
| Service accounts | `<app>-deployer`, `-api`, `-worker`, `-migrator`, `-scheduler` | `10` |
| Cloud SQL instance | `<app>-db` (`DB_INSTANCE` may name a shared instance) | `20` |
| Database | `<app>_db` | `20` |
| IAM database users | `<app>-api@<project>.iam`, `<app>-worker@<project>.iam`, `<app>-migrator@<project>.iam` | `20` |
| Database roles | `<app>_owner`, `<app>_rw`, `<app>_ro` | `30` (SQL in `04-backend-postgres.md`) |
| Workload Identity pool / provider | `<app>-github` / `github` | `40` |
| GitHub repository variables | `WIF_PROVIDER`, `DEPLOYER_SA` | `40` |
| Secret | `<app>-smtp-password` | `60` |
| Cloud Scheduler job | `<app>-purge` | `50` |

The slug is 3–16 lowercase letters and digits starting with a letter: that is valid for every name above (service-account ids
are 6–30 characters; `<app>-migrator@<project>.iam` stays within the 63-character database user limit) and for unquoted SQL identifiers.

## Who may do what

| Identity | Project-level roles | Resource-level roles | Database identity |
|----------|--------------------|----------------------|-------------------|
| `<app>-api` (service) | `cloudsql.client`, `cloudsql.instanceUser` | `secretAccessor` on `<app>-smtp-password` | `<app>-api@<project>.iam` ∈ `<app>_rw` |
| `<app>-worker` (purge and admin jobs) | `cloudsql.client`, `cloudsql.instanceUser` | `secretAccessor` on `<app>-smtp-password` | `<app>-worker@<project>.iam` ∈ `<app>_rw` |
| `<app>-migrator` (migrate job) | `cloudsql.client`, `cloudsql.instanceUser` | none | `<app>-migrator@<project>.iam` ∈ `<app>_owner` |
| `<app>-scheduler` | none | `run.invoker` on job `<app>-worker` | none |
| `<app>-deployer` (GitHub Actions) | `firebasehosting.admin`, `serviceusage.serviceUsageConsumer`, `serviceusage.apiKeysViewer` | `run.developer` on the service and each job; `artifactregistry.writer` on the repository; `serviceAccountUser` on api / worker / migrator | none |
| Project owner (human) | Owner | | `postgres`, only inside script 30 |

Granting `cloudsql.client` at project level lets an identity *connect* to any instance in the project; what it can do afterwards is
limited by the database users that exist. That is why a shared instance (decision D2 below) needs care.

## Tools the human needs

`gcloud` (logged in with `gcloud auth login`), `gh` (`gh auth login`, admin on the repository), `psql` + `pg_isready`, the
**latest** Cloud SQL Auth Proxy v2 (`cloud-sql-proxy`; older builds made with Go 1.24.8/1.25.2 fail TLS verification), `openssl`, and
Node 22+ for the Firebase CLI. For script 30 also run `gcloud auth application-default login` (the proxy uses Application Default
Credentials). Run the scripts from Cloud Shell, Linux, macOS, WSL, or Git Bash on Windows; they need only bash 3.2 (no `mapfile`, no
associative arrays). `.gitattributes` forces LF line endings for `*.sh`.

## Files

**File: `infra/config.sh`**

```bash
# shellcheck shell=bash disable=SC2034
# The only per-app file in infra/. Sourced by every script and by CI; it contains no secrets.
# To manage another environment (for example a staging project) point INFRA_CONFIG at a copy of this file.

APP=myapp                    # slug: 3-16 characters, lowercase letters and digits, starting with a letter
PROJECT_ID=my-gcp-project    # existing GCP project id (not the project number)
REGION=us-west1              # Cloud Run, Cloud SQL and Artifact Registry region
GITHUB_REPO=                 # OWNER/REPO, required by 40-github-wif.sh

# Cloud SQL. Name an existing instance in DB_INSTANCE to share it (20-cloud-sql.sh never modifies an existing instance).
DB_INSTANCE="${APP}-db"
DB_VERSION=POSTGRES_18
DB_TIER=db-g1-small          # shared core: cheapest, no SLA. Production: db-custom-<vCPUs>-<MiB>, e.g. db-custom-2-7680
DB_STORAGE_GB=10             # grows automatically
DB_BACKUP_START=09:00        # UTC

# Cloud Run
API_MIN_INSTANCES=0          # 1 removes cold starts for a monthly fee
API_MAX_INSTANCES=3          # keep max instances x DB_POOL_MAX within the database connection limit (DB-11)
PURGE_SCHEDULE="17 3 * * *"  # cron, UTC: nightly purge of expired sessions, tokens and counters
SCHEDULER_LOCATION="${REGION}"
```

**File: `infra/.shellcheckrc`**

```ini
# Settings for shellcheck and its editor integrations; they apply to every script in infra/.
source-path=SCRIPTDIR
external-sources=true
```

**File: `infra/lib.sh`**

```bash
# shellcheck shell=bash disable=SC2034
# Sourced by every script in infra/ (never run directly). Loads and validates the config, derives every resource
# name from APP and PROJECT_ID, and provides the helpers the scripts share.
set -euo pipefail

INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${INFRA_DIR}/.." && pwd)"

die() { echo "ERROR: $*" >&2; exit 1; }
info() { echo "==> $*"; }
warn() { echo "WARNING: $*" >&2; }

# INFRA_CONFIG and INFRA_PROD_ENV select another environment, for example a staging project.
# shellcheck source=config.sh
source "${INFRA_CONFIG:-${INFRA_DIR}/config.sh}"
PROD_ENV_FILE="${INFRA_PROD_ENV:-${INFRA_DIR}/prod.env}"

[[ "${APP}" =~ ^[a-z][a-z0-9]{2,15}$ ]] ||
  die "APP='${APP}' must be 3-16 lowercase letters or digits, starting with a letter"
[[ "${PROJECT_ID}" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] ||
  die "PROJECT_ID='${PROJECT_ID}' is not a valid GCP project id"
# The standard's sample project id, written in two pieces on purpose: scripts/rename_app.py replaces the whole word everywhere,
# so a guard that spelled it out would end up comparing against the real project and refusing it.
SAMPLE_PROJECT_ID="my-gcp-""project"
[[ "${PROJECT_ID}" != "${SAMPLE_PROJECT_ID}" ]] ||
  die "infra/config.sh still has the sample PROJECT_ID: run scripts/rename_app.py first"
[[ "${REGION}" =~ ^[a-z]+-[a-z]+[0-9]+$ ]] ||
  die "REGION='${REGION}' must look like us-west1"
[[ "${DB_INSTANCE}" =~ ^[a-z][a-z0-9-]*[a-z0-9]$ ]] ||
  die "DB_INSTANCE='${DB_INSTANCE}' is not a valid Cloud SQL instance name"
[[ "${DB_STORAGE_GB}" =~ ^[0-9]+$ ]] ||
  die "DB_STORAGE_GB must be a whole number"
[[ "${API_MIN_INSTANCES}" =~ ^[0-9]+$ && "${API_MAX_INSTANCES}" =~ ^[1-9][0-9]*$ ]] ||
  die "API_MIN_INSTANCES must be a whole number and API_MAX_INSTANCES at least 1"

API_SERVICE="${APP}-api"
DB_NAME="${APP}_db"
DB_OWNER_ROLE="${APP}_owner"
DB_CONNECTION_NAME="${PROJECT_ID}:${REGION}:${DB_INSTANCE}"
IMAGE_REPOSITORY="${APP}-images"
IMAGE_BASE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${IMAGE_REPOSITORY}/${APP}-api"
SMTP_SECRET="${APP}-smtp-password"
WIF_POOL="${APP}-github"
WIF_PROVIDER_ID="github"
SCHEDULER_JOB="${APP}-purge"
SA_NAMES=(deployer api worker migrator scheduler)
PLACEHOLDER_IMAGE="us-docker.pkg.dev/cloudrun/container/hello"   # public sample image for the first deployment

# Pin gcloud to the configured project whatever the workstation default is.
export CLOUDSDK_CORE_PROJECT="${PROJECT_ID}"

sa_email() { printf '%s-%s@%s.iam.gserviceaccount.com' "${APP}" "$1" "${PROJECT_ID}"; }
db_user() { printf '%s-%s@%s.iam' "${APP}" "$1" "${PROJECT_ID}"; }
project_number() { gcloud projects describe "${PROJECT_ID}" --format 'value(projectNumber)'; }
random_secret() { openssl rand -base64 33 | tr -d '/+=\n'; }
need() { command -v "$1" >/dev/null 2>&1 || die "'$1' is required but was not found on PATH"; }
exists() { "$@" >/dev/null 2>&1; }

# retry ATTEMPTS DELAY_SECONDS COMMAND...: IAM and service accounts are eventually consistent.
retry() {
  local attempts="$1" delay="$2" n=1
  shift 2
  until "$@"; do
    if ((n >= attempts)); then return 1; fi
    warn "attempt ${n}/${attempts} failed; retrying in ${delay}s: $*"
    sleep "${delay}"
    n=$((n + 1))
  done
}

# Show where the script is about to act and ask for confirmation (ASSUME_YES=1 skips the question).
confirm_target() {
  local account answer
  account="$(gcloud config get-value account 2>/dev/null || true)"
  [[ -n "${account}" ]] || die "no active gcloud account: run 'gcloud auth login'"
  echo "Account : ${account}"
  echo "Project : ${PROJECT_ID}"
  echo "Region  : ${REGION}"
  echo "App     : ${APP}"
  if [[ "${ASSUME_YES:-0}" != "1" ]]; then
    read -r -p "Continue? [y/N] " answer
    [[ "${answer}" == "y" || "${answer}" == "Y" ]] || die "cancelled"
  fi
}

# --- infra/prod.env: KEY=value lines, applied to every Cloud Run workload ------------------------------------------
PROD_ENV_PAIRS=()
DERIVED_KEYS=" ENVIRONMENT GCP_PROJECT_ID INSTANCE_CONNECTION_NAME DB_NAME DB_OWNER_ROLE DB_IAM_USER "

load_prod_env() {
  local line trimmed key value number=0 seen=" "
  [[ -f "${PROD_ENV_FILE}" ]] || die "${PROD_ENV_FILE} not found"
  PROD_ENV_PAIRS=()
  # Error messages name the line number, never its content.
  while IFS= read -r line || [[ -n "${line}" ]]; do
    number=$((number + 1))
    line="${line%$'\r'}"
    trimmed="${line#"${line%%[![:space:]]*}"}"
    if [[ -z "${trimmed}" || "${trimmed}" == "#"* ]]; then continue; fi
    [[ "${line}" =~ ^[A-Z][A-Z0-9_]*=[^|]*$ ]] ||
      die "prod.env line ${number} is not KEY=value (upper-case key at the start of the line, no '|' in the value)"
    key="${line%%=*}"
    value="${line#*=}"
    [[ "${seen}" != *" ${key} "* ]] || die "prod.env line ${number}: ${key} is listed twice"
    seen+="${key} "
    [[ "${DERIVED_KEYS}" != *" ${key} "* ]] ||
      die "prod.env line ${number}: ${key} is derived from infra/config.sh; remove it"
    if [[ "${key}" == "DATABASE_URL" || "${key}" =~ (^|_)(PASSWORD|SECRET|TOKEN|PRIVATE_KEY|API_KEY)$ ]]; then
      die "prod.env line ${number}: ${key} looks like a secret; keep secrets in Secret Manager (60-smtp-secret.sh)"
    fi
    if [[ "${value}" == [\"\']* || "${value}" == [[:space:]]* || "${value}" == *[[:space:]] ]]; then
      die "prod.env line ${number}: ${key} must not be quoted or start or end with a space"
    fi
    PROD_ENV_PAIRS+=("${line}")
  done <"${PROD_ENV_FILE}"
  ((${#PROD_ENV_PAIRS[@]} > 0)) || die "${PROD_ENV_FILE} has no settings"
}

prod_env_value() {
  local pair
  for pair in ${PROD_ENV_PAIRS[@]+"${PROD_ENV_PAIRS[@]}"}; do
    if [[ "${pair%%=*}" == "$1" ]]; then
      printf '%s' "${pair#*=}"
      return 0
    fi
  done
  return 0
}

# env_string DB_IAM_USER: the value for --set-env-vars. The leading ^|^ makes "|" the list separator, so values such as
# CORS_ORIGINS=https://a,https://b may contain commas (see: gcloud topic escaping).
env_string() {
  local out pair
  out="^|^ENVIRONMENT=prod|GCP_PROJECT_ID=${PROJECT_ID}|INSTANCE_CONNECTION_NAME=${DB_CONNECTION_NAME}"
  out+="|DB_NAME=${DB_NAME}|DB_OWNER_ROLE=${DB_OWNER_ROLE}|DB_IAM_USER=$1"
  for pair in ${PROD_ENV_PAIRS[@]+"${PROD_ENV_PAIRS[@]}"}; do out+="|${pair}"; done
  printf '%s' "${out}"
}
```

**File: `infra/10-project.sh`**

```bash
#!/usr/bin/env bash
# Step 1: project plumbing. APIs, the Artifact Registry repository, the five service accounts and their
# project-level roles. Idempotent. Run by a project Owner:  bash infra/10-project.sh
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need gcloud
confirm_target

info "Enabling APIs (can take a minute)"
gcloud services enable \
  apikeys.googleapis.com artifactregistry.googleapis.com cloudresourcemanager.googleapis.com \
  cloudscheduler.googleapis.com firebase.googleapis.com firebasehosting.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com run.googleapis.com secretmanager.googleapis.com \
  serviceusage.googleapis.com sqladmin.googleapis.com sts.googleapis.com

info "Artifact Registry repository ${IMAGE_REPOSITORY}"
if exists gcloud artifacts repositories describe "${IMAGE_REPOSITORY}" --location "${REGION}"; then
  echo "exists"
else
  gcloud artifacts repositories create "${IMAGE_REPOSITORY}" --repository-format docker \
    --location "${REGION}" --description "${APP} container images"
fi

info "Service accounts"
for name in "${SA_NAMES[@]}"; do
  email="$(sa_email "${name}")"
  if exists gcloud iam service-accounts describe "${email}"; then
    echo "${email} exists"
  else
    gcloud iam service-accounts create "${APP}-${name}" --display-name "${APP} ${name}"
    retry 12 5 gcloud iam service-accounts describe "${email}" >/dev/null
  fi
done

bind_project_role() { # SERVICE_ACCOUNT_NAME ROLE
  retry 6 10 gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member "serviceAccount:$(sa_email "$1")" --role "$2" --condition=None --quiet >/dev/null
}

info "Project roles: runtime identities connect to Cloud SQL"
for name in api worker migrator; do
  for role in roles/cloudsql.client roles/cloudsql.instanceUser; do
    bind_project_role "${name}" "${role}"
  done
done

info "Project roles: the deployer (Firebase Hosting deploys and API checks)"
for role in roles/firebasehosting.admin roles/serviceusage.serviceUsageConsumer roles/serviceusage.apiKeysViewer; do
  bind_project_role deployer "${role}"
done

info "Resource roles: the deployer pushes images and may act as the three runtime identities"
retry 6 10 gcloud artifacts repositories add-iam-policy-binding "${IMAGE_REPOSITORY}" --location "${REGION}" \
  --member "serviceAccount:$(sa_email deployer)" --role roles/artifactregistry.writer --quiet >/dev/null
for name in api worker migrator; do
  retry 6 10 gcloud iam service-accounts add-iam-policy-binding "$(sa_email "${name}")" \
    --member "serviceAccount:$(sa_email deployer)" --role roles/iam.serviceAccountUser \
    --condition=None --quiet >/dev/null
done

echo
echo "Done. Next: bash infra/20-cloud-sql.sh"
echo "Also create the billing budget now (see 11-iam-and-infra.md, 'Human-only steps')."
```

**File: `infra/20-cloud-sql.sh`**

```bash
#!/usr/bin/env bash
# Step 2: Cloud SQL for PostgreSQL. Instance, database and the IAM database users. Idempotent.
# An existing instance is never modified (it may be shared); the script only warns when IAM authentication is off.
#   bash infra/20-cloud-sql.sh
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need gcloud
confirm_target

if exists gcloud sql instances describe "${DB_INSTANCE}"; then
  info "Cloud SQL instance ${DB_INSTANCE} exists; leaving its settings unchanged"
  iam_flag="$(gcloud sql instances describe "${DB_INSTANCE}" --flatten 'settings.databaseFlags[]' \
    --filter 'settings.databaseFlags.name=cloudsql.iam_authentication' \
    --format 'value(settings.databaseFlags.value)')"
  if [[ "${iam_flag}" != "on" ]]; then
    warn "could not confirm the flag cloudsql.iam_authentication=on on ${DB_INSTANCE}. IAM database logins will fail without it."
    warn "Check:  gcloud sql instances describe ${DB_INSTANCE} --format='yaml(settings.databaseFlags)'"
    warn "Fix:    gcloud sql instances patch ${DB_INSTANCE} --database-flags=<every existing flag>,cloudsql.iam_authentication=on"
    warn "        (--database-flags REPLACES the whole list, so include the flags that are already set)"
  fi
else
  info "Creating Cloud SQL instance ${DB_INSTANCE} (${DB_VERSION}, ${DB_TIER}); this takes several minutes"
  gcloud sql instances create "${DB_INSTANCE}" \
    --database-version "${DB_VERSION}" --edition ENTERPRISE --tier "${DB_TIER}" --region "${REGION}" \
    --storage-type SSD --storage-size "${DB_STORAGE_GB}" --storage-auto-increase \
    --ssl-mode ENCRYPTED_ONLY --assign-ip \
    --backup-start-time "${DB_BACKUP_START}" --enable-point-in-time-recovery \
    --deletion-protection \
    --database-flags cloudsql.iam_authentication=on
fi

info "Database ${DB_NAME}"
databases="$(gcloud sql databases list --instance "${DB_INSTANCE}" --format 'value(name)')"
if grep -Fxq "${DB_NAME}" <<<"${databases}"; then
  echo "exists"
else
  gcloud sql databases create "${DB_NAME}" --instance "${DB_INSTANCE}"
fi

info "IAM database users (they have no privileges until script 30 grants the role memberships)"
users="$(gcloud sql users list --instance "${DB_INSTANCE}" --format 'value(name)')"
for name in api worker migrator; do
  user="$(db_user "${name}")"
  if grep -Fxq "${user}" <<<"${users}"; then
    echo "${user} exists"
  elif output="$(gcloud sql users create "${user}" --instance "${DB_INSTANCE}" \
    --type cloud_iam_service_account 2>&1)"; then
    echo "created ${user}"
  elif grep -qiE 'already exists|alreadyExists' <<<"${output}"; then
    echo "${user} exists"
  else
    echo "${output}" >&2
    die "could not create the database user ${user}"
  fi
done

echo
echo "Done. Next: bash infra/30-db-bootstrap.sh"
```

**File: `infra/30-db-bootstrap.sh`**

```bash
#!/usr/bin/env bash
# Step 3: database roles and memberships. Runs backend/bootstrap/001_roles_and_database.sql (or the SQL file you pass)
# as the postgres user through the Cloud SQL Auth Proxy. The postgres password is generated here, used for this run only
# and then replaced by a new random value that nobody sees, so no long-lived superuser secret exists.
# Re-run it after creating more IAM database users, or pass your own SQL file (for example a GRANT for an analyst).
#   gcloud auth application-default login     # once: the proxy uses Application Default Credentials
#   bash infra/30-db-bootstrap.sh [SQL_FILE]
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need gcloud
need cloud-sql-proxy
need psql
need pg_isready
need openssl

DEFAULT_SQL="${REPO_ROOT}/backend/bootstrap/001_roles_and_database.sql"
SQL_FILE="${1:-${DEFAULT_SQL}}"
PROXY_PORT="${PROXY_PORT:-5439}"
[[ -f "${SQL_FILE}" ]] || die "${SQL_FILE} not found"
[[ "${PROXY_PORT}" =~ ^[0-9]{2,5}$ ]] || die "PROXY_PORT must be a port number"

if [[ "${SQL_FILE}" == "${DEFAULT_SQL}" ]]; then
  # The bootstrap SQL names roles and IAM users literally; never run it with the sample names.
  for needle in "'${DB_OWNER_ROLE}'" "'${APP}_rw'" "'${APP}_ro'" \
    "'$(db_user api)'" "'$(db_user worker)'" "'$(db_user migrator)'"; do
    grep -Fq -- "${needle}" "${SQL_FILE}" ||
      die "${SQL_FILE} does not contain ${needle}: run scripts/rename_app.py first (README, 'Rename procedure')"
  done
fi

echo "This sets a temporary password for the 'postgres' user of ${DB_INSTANCE} and replaces it with a new random"
echo "value that nobody sees when the script ends. SQL to run: ${SQL_FILE}"
confirm_target

proxy_pid=""
proxy_log="$(mktemp)"
password=""
password_set=0

rotate_password() {
  local fresh
  fresh="$(random_secret)" || return 1
  [[ ${#fresh} -ge 32 ]] || return 1
  gcloud sql users set-password postgres --instance "${DB_INSTANCE}" --password "${fresh}" --quiet >/dev/null 2>&1
}

cleanup() {
  local status=$?
  trap - EXIT
  if [[ -n "${proxy_pid}" ]]; then
    kill "${proxy_pid}" 2>/dev/null || true
    wait "${proxy_pid}" 2>/dev/null || true
  fi
  if ((password_set)); then
    info "Replacing the postgres password with a new random value"
    if ! rotate_password; then
      warn "could not replace the postgres password. Do it now:"
      warn "  gcloud sql users set-password postgres --instance ${DB_INSTANCE} --prompt-for-password"
    fi
  fi
  rm -f "${proxy_log}"
  exit "${status}"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

info "Setting a one-time password for the postgres user"
password="$(random_secret)"
[[ ${#password} -ge 32 ]] || die "could not generate a password (is openssl working?)"
password_set=1 # from here on, the exit trap replaces the password even if the next command fails
gcloud sql users set-password postgres --instance "${DB_INSTANCE}" --password "${password}" --quiet >/dev/null

info "Starting the Cloud SQL Auth Proxy on 127.0.0.1:${PROXY_PORT}"
cloud-sql-proxy "${DB_CONNECTION_NAME}" --port "${PROXY_PORT}" >"${proxy_log}" 2>&1 &
proxy_pid=$!
ready=0
for ((attempt = 1; attempt <= 30; attempt++)); do
  if ! kill -0 "${proxy_pid}" 2>/dev/null; then
    cat "${proxy_log}" >&2
    die "the proxy exited. Is 'gcloud auth application-default login' done, and is port ${PROXY_PORT} free?"
  fi
  if pg_isready -q -h 127.0.0.1 -p "${PROXY_PORT}"; then
    ready=1
    break
  fi
  sleep 1
done
((ready)) || die "the proxy did not become ready within 30 seconds"

run_psql() { # the password reaches psql through its environment, for this one command only
  PGPASSWORD="${password}" psql \
    "host=127.0.0.1 port=${PROXY_PORT} user=postgres dbname=${DB_NAME} sslmode=disable connect_timeout=15" \
    -X -P pager=off -v ON_ERROR_STOP=1 "$@"
}

info "Running ${SQL_FILE#"${REPO_ROOT}/"}"
run_psql -f "${SQL_FILE}"

info "Role memberships now in place"
run_psql -c "SELECT r.rolname AS role, m.rolname AS member FROM pg_auth_members a JOIN pg_roles r ON r.oid = a.roleid JOIN pg_roles m ON m.oid = a.member WHERE r.rolname IN ('${DB_OWNER_ROLE}', '${APP}_rw', '${APP}_ro') ORDER BY 1, 2"

echo
echo "Done (the postgres password is replaced as this script exits). Next: bash infra/40-github-wif.sh"
```

**File: `infra/40-github-wif.sh`**

```bash
#!/usr/bin/env bash
# Step 4: let GitHub Actions deploy without any stored credential. Creates the Workload Identity pool and OIDC provider,
# lets only this repository's main branch impersonate the deployer service account, and stores the two public
# identifiers the workflow needs as GitHub repository variables (WIF_PROVIDER, DEPLOYER_SA). No keys are created.
#   gh auth login      # once, with admin rights on the repository
#   bash infra/40-github-wif.sh
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need gcloud
need gh
[[ "${GITHUB_REPO:-}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "set GITHUB_REPO=OWNER/REPO in infra/config.sh"
confirm_target

# The numeric ids survive a repository rename or transfer, which a name-based condition would not.
ids="$(gh api "repos/${GITHUB_REPO}" --jq '[.id, .owner.id] | @tsv')"
read -r repo_id owner_id <<<"${ids}"
[[ "${repo_id}" =~ ^[0-9]+$ && "${owner_id}" =~ ^[0-9]+$ ]] ||
  die "could not read the numeric ids of ${GITHUB_REPO} (is 'gh auth login' done?)"

number="$(project_number)"
pool_path="projects/${number}/locations/global/workloadIdentityPools/${WIF_POOL}"
provider_path="${pool_path}/providers/${WIF_PROVIDER_ID}"

info "Workload Identity pool ${WIF_POOL}"
if exists gcloud iam workload-identity-pools describe "${WIF_POOL}" --location global; then
  echo "exists"
else
  gcloud iam workload-identity-pools create "${WIF_POOL}" --location global --display-name "${APP} GitHub Actions"
fi

info "OIDC provider ${WIF_PROVIDER_ID}: only ${GITHUB_REPO} (repository ${repo_id}), refs/heads/main, push or manual runs"
mapping="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id"
mapping+=",attribute.repository_owner_id=assertion.repository_owner_id,attribute.ref=assertion.ref"
mapping+=",attribute.event_name=assertion.event_name"
condition="assertion.repository_id=='${repo_id}' && assertion.repository_owner_id=='${owner_id}'"
condition+=" && assertion.ref=='refs/heads/main' && assertion.event_name in ['push','workflow_dispatch']"
if exists gcloud iam workload-identity-pools providers describe "${WIF_PROVIDER_ID}" \
  --workload-identity-pool "${WIF_POOL}" --location global; then
  verb=update-oidc
else
  verb=create-oidc
fi
gcloud iam workload-identity-pools providers "${verb}" "${WIF_PROVIDER_ID}" \
  --workload-identity-pool "${WIF_POOL}" --location global --display-name "GitHub (${APP})" \
  --issuer-uri "https://token.actions.githubusercontent.com" \
  --attribute-mapping "${mapping}" --attribute-condition "${condition}"

info "Allowing the repository to impersonate $(sa_email deployer)"
retry 6 10 gcloud iam service-accounts add-iam-policy-binding "$(sa_email deployer)" \
  --member "principalSet://iam.googleapis.com/${pool_path}/attribute.repository_id/${repo_id}" \
  --role roles/iam.workloadIdentityUser --condition=None --quiet >/dev/null

info "Setting the repository variables WIF_PROVIDER and DEPLOYER_SA (public identifiers, not secrets)"
gh variable set WIF_PROVIDER --body "${provider_path}" --repo "${GITHUB_REPO}"
gh variable set DEPLOYER_SA --body "$(sa_email deployer)" --repo "${GITHUB_REPO}"

echo
echo "Done. Also protect main on GitHub (required reviews, no force pushes): whoever can merge to main can deploy."
echo "Next: the human-only steps in 11-iam-and-infra.md, then bash infra/50-first-deploy.sh"
```

**File: `infra/deploy.sh`**

```bash
#!/usr/bin/env bash
# Deploys the Cloud Run service and jobs. CI (.github/workflows/deploy.yml) and 50-first-deploy.sh both call this
# script, so a release and the first deployment configure the workloads identically. It never prompts.
#   bash infra/deploy.sh release IMAGE     migrate job -> run the migration -> API service -> worker and admin jobs
#   bash infra/deploy.sh api IMAGE         the API service only
#   bash infra/deploy.sh job NAME IMAGE    one job: migrate | worker | admin
#   bash infra/deploy.sh run-migrate       execute the migrate job and wait for it
#   bash infra/deploy.sh url               print the API service URL
#   bash infra/deploy.sh validate          check infra/config.sh and infra/prod.env only (no gcloud, no network)
# IMAGE is a digest reference (REGISTRY/PATH@sha256:...) built by CI; the public placeholder image is also accepted.
# Plain environment variables are REPLACED from infra/prod.env on every deploy, so prod.env is the single source of truth.
# Secret-backed variables (SMTP_PASSWORD) are left alone; 60-smtp-secret.sh attaches them. Public access to the API is
# granted once by 50-first-deploy.sh: the deployer cannot change IAM policies, so no deploy ever touches it.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
[[ "${1:-}" == "validate" ]] || need gcloud

usage() {
  echo "usage: bash infra/deploy.sh release IMAGE | api IMAGE | job NAME IMAGE | run-migrate | url | validate" >&2
  exit 2
}

check_image() {
  [[ "$1" =~ ^[a-z0-9][a-z0-9./_-]*(@sha256:[0-9a-f]{64}|:[A-Za-z0-9._-]+)?$ ]] ||
    die "'$1' is not a container image reference"
  if [[ "$1" != *"@sha256:"* && "$1" != "${PLACEHOLDER_IMAGE}" ]]; then
    warn "the image is not a digest reference, so its tag can move; CI always passes a digest"
  fi
}

# Every workload, the migrate job included, starts the application with ENVIRONMENT=prod, which refuses unsafe settings.
validate_prod_env() {
  local base cors
  load_prod_env
  base="$(prod_env_value APP_BASE_URL)"
  [[ "${base}" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?$ ]] ||
    die "prod.env: APP_BASE_URL must be an https origin without a path or trailing slash, e.g. https://${PROJECT_ID}.web.app"
  cors="$(prod_env_value CORS_ORIGINS)"
  [[ ",${cors// /}," == *",${base},"* ]] ||
    die "prod.env: CORS_ORIGINS must list APP_BASE_URL (${base}) as one of its comma-separated origins"
  [[ "$(prod_env_value EMAIL_BACKEND)" == "smtp" ]] || die "prod.env: EMAIL_BACKEND must be smtp"
  [[ -n "$(prod_env_value EMAIL_FROM)" ]] || die "prod.env: EMAIL_FROM is required"
  [[ -n "$(prod_env_value SMTP_HOST)" ]] || die "prod.env: SMTP_HOST is required (decision D3 in 11-iam-and-infra.md)"
  if grep -Fq -- "${SAMPLE_PROJECT_ID}" "${PROD_ENV_FILE}"; then
    die "prod.env still contains the sample project id: run scripts/rename_app.py or edit the file"
  fi
  if grep -q 'example\.com' "${PROD_ENV_FILE}"; then
    warn "prod.env still contains example.com values; links and mail will not work until they are replaced"
  fi
}

deploy_api() { # IMAGE
  info "Deploying ${API_SERVICE} (${1})"
  gcloud run deploy "${API_SERVICE}" --region "${REGION}" --image "$1" \
    --service-account "$(sa_email api)" \
    --cpu 1 --memory 512Mi --concurrency 20 --timeout 60 \
    --min-instances "${API_MIN_INSTANCES}" --max-instances "${API_MAX_INSTANCES}" \
    --cpu-boost --labels "app=${APP}" \
    --set-env-vars "$(env_string "$(db_user api)")" --quiet
  # After a manual rollback Cloud Run keeps the pinned traffic split for later deployments, so the new revision would
  # receive no traffic while CI reports success. A release always serves the revision it just deployed.
  gcloud run services update-traffic "${API_SERVICE}" --region "${REGION}" --to-latest --quiet
}

deploy_job() { # NAME IMAGE
  local name="$1" image="$2" sa timeout args
  case "${name}" in
    migrate) sa=migrator timeout=900 args="-m,app.jobs.migrate" ;;
    worker) sa=worker timeout=300 args="-m,app.jobs.worker,purge" ;;
    admin) sa=worker timeout=120 args="-m,app.auth.cli,--help" ;; # harmless default; create-admin.sh passes the real arguments
    *) die "unknown job '${name}' (migrate, worker or admin)" ;;
  esac
  info "Deploying job ${APP}-${name} (${image})"
  gcloud run jobs deploy "${APP}-${name}" --region "${REGION}" --image "${image}" \
    --service-account "$(sa_email "${sa}")" \
    --command python --args="${args}" \
    --tasks 1 --parallelism 1 --max-retries 0 --task-timeout "${timeout}" \
    --cpu 1 --memory 512Mi --labels "app=${APP}" \
    --set-env-vars "$(env_string "$(db_user "${sa}")")" --quiet
}

run_migrate() {
  info "Running the migration job ${APP}-migrate"
  if ! gcloud run jobs execute "${APP}-migrate" --region "${REGION}" --wait --quiet; then
    die "the migration failed, so the API was not updated and the previous revision keeps serving. Read the execution's log in Cloud Run > Jobs > ${APP}-migrate (or: gcloud logging read 'resource.type=\"cloud_run_job\" AND resource.labels.job_name=\"${APP}-migrate\"' --limit 50 --freshness 1h --format 'value(timestamp,jsonPayload.message,jsonPayload.exception,textPayload)')"
  fi
}

service_url() {
  gcloud run services describe "${API_SERVICE}" --region "${REGION}" --format 'value(status.url)'
}

case "${1:-}" in
  release)
    [[ $# -eq 2 ]] || usage
    check_image "$2"
    validate_prod_env
    deploy_job migrate "$2"
    run_migrate
    deploy_api "$2"
    deploy_job worker "$2"
    deploy_job admin "$2"
    ;;
  api)
    [[ $# -eq 2 ]] || usage
    check_image "$2"
    validate_prod_env
    deploy_api "$2"
    ;;
  job)
    [[ $# -eq 3 ]] || usage
    check_image "$3"
    validate_prod_env
    deploy_job "$2" "$3"
    ;;
  run-migrate)
    [[ $# -eq 1 ]] || usage
    run_migrate
    ;;
  url)
    [[ $# -eq 1 ]] || usage
    service_url
    ;;
  validate)
    [[ $# -eq 1 ]] || usage
    validate_prod_env
    info "valid: ${PROD_ENV_FILE}"
    ;;
  *) usage ;;
esac
```

**File: `infra/50-first-deploy.sh`**

```bash
#!/usr/bin/env bash
# Step 5: create the Cloud Run service and the three jobs with a public placeholder image (nothing is built or pushed
# locally), make the API reachable, give the deployer rights on exactly those four resources, and create the nightly
# purge schedule. Existing resources are left alone, so re-running never replaces a real image with the placeholder.
# The first push to main makes CI deploy the real image.
#   bash infra/50-first-deploy.sh
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need gcloud
confirm_target

info "Checking what scripts 10 and 20 created"
exists gcloud artifacts repositories describe "${IMAGE_REPOSITORY}" --location "${REGION}" ||
  die "Artifact Registry repository ${IMAGE_REPOSITORY} is missing: run infra/10-project.sh"
exists gcloud sql instances describe "${DB_INSTANCE}" ||
  die "Cloud SQL instance ${DB_INSTANCE} is missing: run infra/20-cloud-sql.sh"
for name in "${SA_NAMES[@]}"; do
  exists gcloud iam service-accounts describe "$(sa_email "${name}")" ||
    die "service account $(sa_email "${name}") is missing: run infra/10-project.sh"
done

DEPLOY="${INFRA_DIR}/deploy.sh"
if exists gcloud run services describe "${API_SERVICE}" --region "${REGION}"; then
  info "${API_SERVICE} exists; leaving it as it is"
else
  bash "${DEPLOY}" api "${PLACEHOLDER_IMAGE}"
fi
for job in migrate worker admin; do
  if exists gcloud run jobs describe "${APP}-${job}" --region "${REGION}"; then
    info "${APP}-${job} exists; leaving it as it is"
  else
    bash "${DEPLOY}" job "${job}" "${PLACEHOLDER_IMAGE}"
  fi
done

info "Making the API reachable from browsers (the application enforces authentication)"
if ! gcloud run services add-iam-policy-binding "${API_SERVICE}" --region "${REGION}" \
  --member allUsers --role roles/run.invoker --condition=None --quiet >/dev/null; then
  die "could not grant public access; an organisation policy probably blocks allUsers (decision D5 in 11-iam-and-infra.md)"
fi

info "Letting the deployer deploy the service and the three jobs, and nothing else in Cloud Run"
retry 6 10 gcloud run services add-iam-policy-binding "${API_SERVICE}" --region "${REGION}" \
  --member "serviceAccount:$(sa_email deployer)" --role roles/run.developer --condition=None --quiet >/dev/null
for job in migrate worker admin; do
  retry 6 10 gcloud run jobs add-iam-policy-binding "${APP}-${job}" --region "${REGION}" \
    --member "serviceAccount:$(sa_email deployer)" --role roles/run.developer --quiet >/dev/null
done

info "Letting the scheduler start the purge job and nothing else"
retry 6 10 gcloud run jobs add-iam-policy-binding "${APP}-worker" --region "${REGION}" \
  --member "serviceAccount:$(sa_email scheduler)" --role roles/run.invoker --quiet >/dev/null

info "Cloud Scheduler job ${SCHEDULER_JOB} (${PURGE_SCHEDULE} UTC)"
if exists gcloud scheduler jobs describe "${SCHEDULER_JOB}" --location "${SCHEDULER_LOCATION}"; then
  verb=update
else
  verb=create
fi
gcloud scheduler jobs "${verb}" http "${SCHEDULER_JOB}" --location "${SCHEDULER_LOCATION}" \
  --schedule "${PURGE_SCHEDULE}" --time-zone UTC \
  --uri "https://run.googleapis.com/v2/projects/${PROJECT_ID}/locations/${REGION}/jobs/${APP}-worker:run" \
  --http-method POST --oauth-service-account-email "$(sa_email scheduler)"

echo
echo "Done. The service and jobs run the placeholder image until CI deploys the real one."
echo "Next: bash infra/60-smtp-secret.sh, then push to main."
```

**File: `infra/60-smtp-secret.sh`**

```bash
#!/usr/bin/env bash
# Step 6, and again for every credential rotation: store the SMTP password in Secret Manager and attach that exact
# version to the API service and the admin job as SMTP_PASSWORD. The password is read without echo, never written to
# disk and never placed on a command line. CI deploys leave the attachment in place, so the deployer needs no
# Secret Manager role. Run it after 50-first-deploy.sh (the service and job must exist).
#   bash infra/60-smtp-secret.sh
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need gcloud
load_prod_env
smtp_host="$(prod_env_value SMTP_HOST)"
smtp_user="$(prod_env_value SMTP_USER)"
echo "SMTP server: ${smtp_host:-<SMTP_HOST is not set in prod.env>}"
echo "SMTP user  : ${smtp_user:-<SMTP_USER is not set in prod.env>}"
confirm_target

exists gcloud run services describe "${API_SERVICE}" --region "${REGION}" ||
  die "service ${API_SERVICE} not found: run infra/50-first-deploy.sh first"
exists gcloud run jobs describe "${APP}-admin" --region "${REGION}" ||
  die "job ${APP}-admin not found: run infra/50-first-deploy.sh first"

if exists gcloud secrets describe "${SMTP_SECRET}"; then
  echo "secret ${SMTP_SECRET} exists"
else
  gcloud secrets create "${SMTP_SECRET}" --replication-policy automatic --labels "app=${APP}"
fi
for name in api worker; do # the admin job runs as the worker identity
  retry 6 10 gcloud secrets add-iam-policy-binding "${SMTP_SECRET}" \
    --member "serviceAccount:$(sa_email "${name}")" --role roles/secretmanager.secretAccessor \
    --condition=None --quiet >/dev/null
done

read -r -s -p "SMTP password (input is hidden): " smtp_password
echo
[[ -n "${smtp_password}" ]] || die "no password entered"
version_name="$(printf '%s' "${smtp_password}" | gcloud secrets versions add "${SMTP_SECRET}" --data-file=- --format 'value(name)')"
smtp_password=""
version="${version_name##*/}"
[[ "${version}" =~ ^[0-9]+$ ]] ||
  die "the version was added but its number could not be read; list it with: gcloud secrets versions list ${SMTP_SECRET}"

# Pinning the version (not "latest") means a rotation creates a new revision and old instances never mix versions.
info "Attaching ${SMTP_SECRET} version ${version} as SMTP_PASSWORD"
gcloud run services update "${API_SERVICE}" --region "${REGION}" \
  --update-secrets "SMTP_PASSWORD=${SMTP_SECRET}:${version}" --quiet
gcloud run jobs update "${APP}-admin" --region "${REGION}" \
  --update-secrets "SMTP_PASSWORD=${SMTP_SECRET}:${version}" --quiet

echo
echo "Done. After confirming mail works, disable the previous version:"
echo "  gcloud secrets versions disable <OLD_VERSION> --secret ${SMTP_SECRET}"
```

**File: `infra/create-admin.sh`**

```bash
#!/usr/bin/env bash
# Creates or promotes an administrator by running the <app>-admin Cloud Run job. No public route creates administrators.
#   bash infra/create-admin.sh admin@example.com                      # e-mails a one-hour set-password link
#   bash infra/create-admin.sh admin@example.com --print-reset-link   # prints a 30-minute link instead (SMTP not working yet)
# --print-reset-link is refused by the application once any administrator exists.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need gcloud

email="${1:-}"
mode="${2:-}"
email_re='^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$' # also keeps the argument list free of delimiters
[[ "${email}" =~ ${email_re} ]] || die "usage: bash infra/create-admin.sh EMAIL [--print-reset-link]"
[[ -z "${mode}" || "${mode}" == "--print-reset-link" ]] || die "usage: bash infra/create-admin.sh EMAIL [--print-reset-link]"
confirm_target

started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
args="^|^-m|app.auth.cli|create-admin|--email|${email}"
if [[ "${mode}" == "--print-reset-link" ]]; then args+="|--print-reset-link"; fi

info "Running ${APP}-admin"
if ! gcloud run jobs execute "${APP}-admin" --region "${REGION}" --args "${args}" --wait --quiet; then
  die "the job failed. Exit code 1 = failure (read the log), 2 = invalid e-mail, 3 = --print-reset-link is not allowed once an administrator exists"
fi

if [[ "${mode}" == "--print-reset-link" ]]; then
  filter="resource.type=\"cloud_run_job\" AND resource.labels.job_name=\"${APP}-admin\""
  filter+=" AND timestamp>=\"${started}\" AND textPayload:\"/reset-password#token=\""
  link=""
  for ((attempt = 1; attempt <= 12; attempt++)); do
    raw="$(gcloud logging read "${filter}" --limit 1 --format 'value(textPayload)' 2>/dev/null || true)"
    link="$(grep -oE 'https://[^[:space:]]*/reset-password#token=[^[:space:]]+' <<<"${raw}" | head -n 1 || true)"
    if [[ -n "${link}" ]]; then break; fi
    sleep 5
  done
  [[ -n "${link}" ]] || die "the link is not in the logs yet; read the ${APP}-admin job's latest execution log in Cloud Run"
  echo
  echo "Single-use set-password link, valid for 30 minutes. Treat it like a password and open it right away:"
  echo "${link}"
else
  echo "Done. A set-password e-mail was sent to ${email}."
fi
```

**File: `infra/prod.env`**

```bash
# Non-secret production settings. infra/deploy.sh applies exactly these as the plain environment variables of the API
# service and of every job on each deploy, so removing a line here removes the variable from Cloud Run.
# One KEY=value per line. No quotes, no '|' characters, no secrets (the SMTP password lives in Secret Manager:
# infra/60-smtp-secret.sh). Do not list the settings infra/lib.sh derives: ENVIRONMENT, GCP_PROJECT_ID,
# INSTANCE_CONNECTION_NAME, DB_NAME, DB_OWNER_ROLE, DB_IAM_USER.
LOG_LEVEL=INFO
APP_BASE_URL=https://my-gcp-project.web.app
CORS_ORIGINS=https://my-gcp-project.web.app,https://my-gcp-project.firebaseapp.com
TRUSTED_PROXY_HOPS=1
DB_POOL_MAX=5
REQUIRE_VERIFIED_EMAIL=true
PASSWORD_BREACH_CHECK=true
EMAIL_BACKEND=smtp
EMAIL_FROM=MyApp <no-reply@example.com>
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=replace-with-the-smtp-username
# Public identifier for "Sign in with Google" (decision D8); the frontend build reads it from here too.
# GOOGLE_OAUTH_CLIENT_ID=1234567890-example.apps.googleusercontent.com
```

## Human-only steps

What the scripts cannot do: it needs a person, a browser, a billing relationship or a third party. The coding agent lists
these for the human and **stops**. It does not attempt them and never asks for, pastes or prints a credential. In the shell
where you run them, `export CLOUDSDK_CORE_PROJECT=PROJECT_ID` so that every `gcloud` command below targets the right project.

### Before script 10

1. **A GCP project with billing enabled**, and you as its Owner. Choose a globally unique project id (6–30 characters:
   lowercase letters, digits, hyphens). One project per app and environment is the default; sharing one project between apps is
   possible, but then every project-level binding in this document applies to all of them.
2. **Sign in:** `gcloud auth login`, `gh auth login` (admin rights on the repository) and, for script 30,
   `gcloud auth application-default login`. The scripts pin `gcloud` to the configured project, so the workstation's default
   project does not matter.
3. **Check the rename and fill in the configuration.** The agent already ran `scripts/rename_app.py` (`01-conversion-playbook.md`,
   phase 2); if it did not, run it now (`README.md`, "Rename procedure"). Then edit `infra/config.sh` (`GITHUB_REPO`, region,
   sizes) and `infra/prod.env` (`APP_BASE_URL`, `CORS_ORIGINS`, `EMAIL_FROM`, `SMTP_HOST`, `SMTP_USER`).
4. **Take decisions D2, D3 and D5–D9** (below). D1 is in `01-conversion-playbook.md` and D4 in `05-auth-spec.md`.

### Before the first push to `main`

5. **Firebase.** Add Firebase to the project and make sure its default Hosting site exists (accepting the Firebase terms is a
   human action):

   ```bash
   npx --yes firebase-tools@15.33.0 login
   npx --yes firebase-tools@15.33.0 projects:addfirebase PROJECT_ID
   npx --yes firebase-tools@15.33.0 hosting:sites:list --project PROJECT_ID
   # only if the list is empty:
   npx --yes firebase-tools@15.33.0 hosting:sites:create PROJECT_ID --project PROJECT_ID
   ```

   The default site id equals the project id, so the app is served at `https://PROJECT_ID.web.app` and
   `https://PROJECT_ID.firebaseapp.com`; `APP_BASE_URL` and `CORS_ORIGINS` in `prod.env` must match. *Verify on the first deploy:*
   whether `projects:addfirebase` creates the default site by itself.
6. **"Sign in with Google" (decision D8). Skip this if you leave it off.** In the Google Cloud console open *Google Auth
   Platform* (formerly *APIs & Services → OAuth consent screen*), configure the branding and audience, then create an OAuth
   client of type **Web application**:
   - *Authorized JavaScript origins:* `https://PROJECT_ID.web.app`, `https://PROJECT_ID.firebaseapp.com` and any custom domain.
     No redirect URIs and no client secret are needed: the app uses Google's ID-token (button) flow.
   - Put the localhost origins (`http://localhost:5173`, `http://localhost:4173`) on a **second, development-only client**, so
     the production client lists https origins only.
   - The client id is public. Put it in `prod.env` as `GOOGLE_OAUTH_CLIENT_ID` (CI also builds it into the frontend as
     `VITE_GOOGLE_CLIENT_ID`) and, for the development client, in each developer's `frontend/.env.local`.
   - An audience in *Testing* status admits only the listed test users; publish it (*In production*) so anyone can sign in.
     The scopes the app uses (`openid`, `email`, `profile`) are the non-sensitive ones; read what the console says on publishing.
7. **E-mail (decision D3).** Choose a provider with SMTP submission using **STARTTLS on port 587 (or 2525)**. The sender does not
   support implicit-TLS port 465 and Google Cloud blocks outbound port 25. Verify the sending domain with the provider (SPF, DKIM
   and DMARC records in DNS), put `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER` and `EMAIL_FROM` into `prod.env`, and keep the SMTP
   password for script 60. Until mail works, create the first administrator with `--print-reset-link`.
8. **Billing budget (decision D9).** Budgets alert; they never stop spending. Creating one needs a role on the billing account
   (for example Billing Account Administrator); project Owner alone is not enough.

   ```bash
   gcloud services enable billingbudgets.googleapis.com cloudbilling.googleapis.com --project PROJECT_ID
   gcloud billing accounts list
   gcloud projects describe PROJECT_ID --format 'value(projectNumber)'
   gcloud billing budgets create --billing-account=BILLING_ACCOUNT_ID --display-name="myapp monthly" \
     --budget-amount=50USD --filter-projects=projects/PROJECT_NUMBER \
     --threshold-rule=percent=0.5 --threshold-rule=percent=0.8 --threshold-rule=percent=1.0
   ```

   The thresholds alert at 25, 40 and 50 USD; by default the alerts go to the billing account's administrators and users.
9. **Branch protection on `main`.** A push to `main` deploys to production with the deployer identity, so require a pull request
   and the `check` status, forbid direct and force pushes, and add a `CODEOWNERS` entry that requires an owner's review for
   `.github/` and `infra/` (see "Residual risks").
10. **Only if script 50 stops at "could not grant public access": decision D5.** An organisation policy blocks `allUsers`.

## Runbook: first deployment, in order

| # | Who | Action | Result |
|---|-----|--------|--------|
| 0 | agent | Convert the app (`01-conversion-playbook.md`, phases 0–8); every test green | A branch ready to push |
| 1 | human | Human-only steps 1–4 | Project, logins, `config.sh` and `prod.env` filled in |
| 2 | human | `bash infra/10-project.sh` | APIs, Artifact Registry, five service accounts, project roles |
| 3 | human | `bash infra/20-cloud-sql.sh` | Instance, database, three IAM database users |
| 4 | human | `bash infra/30-db-bootstrap.sh` | Database roles and memberships; `postgres` password rotated away |
| 5 | human | `bash infra/40-github-wif.sh` | Workload Identity pool and provider; `WIF_PROVIDER` and `DEPLOYER_SA` repository variables |
| 6 | human | Human-only steps 5–9 | Hosting site, optional OAuth client, mail provider, budget, branch protection |
| 7 | human | `bash infra/50-first-deploy.sh` | Service and jobs on a placeholder image, public access, deployer rights, nightly schedule |
| 8 | human | `bash infra/60-smtp-secret.sh` | SMTP password in Secret Manager, attached to the service and the admin job |
| 9 | human | Merge or push to `main` | CI: `check` → migrate job → API revision → Hosting → live smoke test |
| 10 | human | `bash infra/create-admin.sh you@example.com` (add `--print-reset-link` while mail is not working) | The first administrator |
| 11 | agent + human | `13-checklists-and-pitfalls.md`, "Verify after the first deploy" | Evidence for every item marked "verify on the first deploy" |

Step 10 needs the real image: the admin job runs the application, which the placeholder does not contain.

## Ongoing operations

`myapp` and `REGION` stand for your slug and region. Run these as a human with the rights each one needs, after
`export CLOUDSDK_CORE_PROJECT=PROJECT_ID`.

### Release and configuration

- **Release:** merge to `main`. CI runs the checks, builds one image, runs the migration job, deploys the API revision and the
  jobs, then deploys Hosting (`12-cicd.md`).
- **Change a setting:** edit `infra/prod.env` and merge. Every deploy replaces the plain environment variables with that file, and
  `infra/` is not in the workflow's `paths-ignore`, so the change deploys. Edits made in the console to plain variables are
  overwritten by the next deploy.
- **CI unavailable:** build and push the image yourself, then run `bash infra/deploy.sh release REGISTRY/PATH@sha256:DIGEST`. It is
  the same code path CI runs.

### Roll back

```bash
gcloud run revisions list --service myapp-api --region REGION --limit 5
gcloud run services update-traffic myapp-api --region REGION --to-revisions=REVISION=100
```

A rollback moves traffic only. It does not undo a migration, so every migration must stay compatible with the previous release
(expand/contract, `12-cicd.md`). Cloud Run keeps a manually set traffic split for all later deployments, which is why
`infra/deploy.sh api` ends with `update-traffic --to-latest`: the next merge returns to the newest revision. Prefer fixing forward
or reverting the commit over leaving production pinned to an old revision. Roll the Hosting site back in the Firebase console
(Hosting → release history) or by reverting the commit.

### Rotate the SMTP password

Re-run `bash infra/60-smtp-secret.sh`: it stores a new secret version and pins it on the service (new revision) and on the admin
job. When you no longer need to roll back to revisions that pinned the old version, disable it:

```bash
gcloud secrets versions list myapp-smtp-password
gcloud secrets versions disable OLD_VERSION --secret myapp-smtp-password
```

A disabled version cannot be read, so a revision that still pins it cannot start new instances.

### Add an analyst (read-only database access)

The analyst becomes an IAM database user in `myapp_ro`, which sees only the `app` schema and never `auth.*`.

```bash
gcloud sql users create person@example.com --instance myapp-db --type=cloud_iam_user
gcloud projects add-iam-policy-binding PROJECT_ID --member user:person@example.com --role roles/cloudsql.client
gcloud projects add-iam-policy-binding PROJECT_ID --member user:person@example.com --role roles/cloudsql.instanceUser
printf 'GRANT myapp_ro TO "person@example.com";\n' > grant-analyst.sql
bash infra/30-db-bootstrap.sh grant-analyst.sql
```

The analyst then runs, after `gcloud auth application-default login`:

```bash
cloud-sql-proxy --auto-iam-authn --port 5433 PROJECT_ID:REGION:myapp-db
psql "host=127.0.0.1 port=5433 dbname=myapp_db user=person@example.com sslmode=disable"
```

`--auto-iam-authn` supplies the IAM token as the password; `sslmode=disable` only describes the loopback hop to the proxy, which
encrypts the rest of the way. Remove the analyst by deleting the IAM database user and the two project bindings.

### Back up and restore

Backups and point-in-time recovery are on (script 20). Prefer a **clone** to an in-place restore, because it leaves the current
database untouched until you have looked at the result:

```bash
gcloud sql instances clone myapp-db myapp-db-restored --point-in-time=2026-01-31T12:30:00Z
```

To make the app use the clone, set `DB_INSTANCE=myapp-db-restored` in `infra/config.sh`, run `bash infra/20-cloud-sql.sh` and
`bash infra/30-db-bootstrap.sh` (both are idempotent: they add whatever the clone lacks and warn if IAM authentication is off),
then deploy so that `INSTANCE_CONNECTION_NAME` changes. *Verify by rehearsing it once, before you need it.* An in-place restore
(`gcloud sql backups list --instance myapp-db`, then `gcloud sql backups restore BACKUP_ID --restore-instance=myapp-db
--backup-instance=myapp-db`) overwrites the instance's data.

### Logs and monitoring

The application writes JSON lines to stdout (`severity`, `message`, `logging.googleapis.com/trace`), which Cloud Logging parses.
The text is therefore in `jsonPayload.message` and a traceback in `jsonPayload.exception`; `textPayload` is empty for these
entries. Only a plain `print`, such as the link of `create-admin.sh --print-reset-link`, lands in `textPayload`.

```bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="myapp-api" AND severity>=ERROR' \
  --limit 20 --freshness 1d --format 'value(timestamp,jsonPayload.message,jsonPayload.exception,textPayload)'
gcloud logging read 'resource.type="cloud_run_job" AND resource.labels.job_name="myapp-worker" AND severity>=ERROR' \
  --limit 20 --freshness 1d --format 'value(timestamp,jsonPayload.message,jsonPayload.exception,textPayload)'
```

Set up three alerts in Cloud Monitoring, by e-mail, once: an uptime check on the API's `/health`; a 5xx-ratio alert on
`run.googleapis.com/request_count` (`response_code_class="5xx"`); a log-based alert on `severity>=ERROR` for resource type
`cloud_run_job` (a failed purge job otherwise goes unnoticed). They are recommendations, not scripted.

### Artifact Registry cleanup (optional)

Save this as `policy.json`; the Keep rule wins over the Delete rule, so the newest ten images always stay:

```json
[
  {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "any", "olderThan": "30d"}},
  {"name": "keep-recent", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 10}}
]
```

```bash
gcloud artifacts repositories set-cleanup-policies myapp-images --location REGION --policy=policy.json --dry-run
```

Run it again without `--dry-run` once the dry run lists what you expect. Cloud Run revisions refer to images by digest, so
keep at least as many versions as you may want to roll back to. Policies take effect within about a day.

### Teardown

The simplest teardown deletes the project (`gcloud projects delete PROJECT_ID`, recoverable for 30 days). To remove only this
app, first turn off deletion protection (`gcloud sql instances patch myapp-db --no-deletion-protection`), then delete the Cloud SQL
instance (never a shared one), the Cloud Run resources, the Scheduler job, the secret, the registry and the Workload Identity
pool. Cloud SQL instance names stay unavailable for about a week after deletion and Workload Identity pool ids for 30 days (a
deleted pool can be undeleted), so recreating the same slug in the same project at once fails on a name clash.

## Decisions

D1 (server-side rendering) is in `01-conversion-playbook.md` and D4 (token transport) in `05-auth-spec.md`. For each decision the
agent proposes the default, states its consequence in one sentence and waits for the human.

### D2 — Dedicated or shared Cloud SQL instance

*Default: dedicated.* Script 20 creates `<app>-db`. To share an existing instance, set `DB_INSTANCE` in `infra/config.sh` before
running script 20: it then creates only this app's database and IAM database users, and warns if the instance lacks
`cloudsql.iam_authentication=on` (enabling the flag may restart the instance, and `--database-flags` replaces the whole list).
Sharing means:

- The project-level `cloudsql.client` role of every runtime identity covers every instance in the project. What an identity can do
  afterwards is limited by the database users that exist, and the bootstrap SQL revokes `PUBLIC` access to each database.
- The pool rule (DB-11) becomes a **sum**: over all apps, `max-instances × DB_POOL_MAX` stays within 0.8 × `max_connections`.
- Backups, maintenance windows, upgrades and load are shared.

### D3 — E-mail provider and sending domain

*No default: a required choice.* `deploy.sh` refuses to deploy while `SMTP_HOST` is empty. You need a provider with SMTP submission
over **STARTTLS on port 587 or 2525**, a sending domain authenticated with SPF, DKIM and DMARC, and an `EMAIL_FROM` on that domain.
A provider that offers only an HTTPS API needs one more class implementing the `EmailSender` protocol and a new `EMAIL_BACKEND`
value in `build_sender` (`07-auth-api.md`). While mail does not work, registration and password-reset e-mails do not arrive; create
the first administrator with `create-admin.sh EMAIL --print-reset-link`.

### D5 — An organisation policy blocks public access

Symptom: script 50 stops with "could not grant public access" because a Domain Restricted Sharing policy rejects `allUsers`.
The browser must reach the API, so choose one of these with the organisation's administrator, not around them:

1. An exception to the policy for this project (then re-run script 50).
2. Turn off Cloud Run's invoker IAM check instead of granting `allUsers`:
   `gcloud run services update myapp-api --region REGION --no-invoker-iam-check`. Google documents the flag as the way to serve a
   public service under Domain Restricted Sharing. *Verify on the first deploy* that the setting survives `deploy.sh api`
   (the script never passes `--invoker-iam-check`, so it should).
3. Put the service behind a load balancer pattern the organisation already approves.

### D6 — Cloud SQL version, edition, tier and availability

*Default:* PostgreSQL 18, Enterprise edition, `db-g1-small` (shared core, 1 vCPU, 1.7 GB), 10 GB SSD that grows automatically,
one zone, backups with point-in-time recovery. Google's availability SLA covers only instances with high availability and
excludes shared-core and single-zone instances, so the default has **no SLA**. For production traffic use
`DB_TIER=db-custom-<vCPUs>-<MiB>` and `--availability-type=REGIONAL` (high availability, about twice the price). Script 20 never
modifies an existing instance: change the tier or availability by hand (`gcloud sql instances patch myapp-db --tier=db-custom-2-7680`
restarts it), then update `config.sh` so a rebuild matches. `max_connections` depends on the tier: read it with `SHOW max_connections`
and re-check DB-11 whenever the tier, `API_MAX_INSTANCES` or `DB_POOL_MAX` changes.

### D7 — Environments

*Default: one environment.* The scripts accept another environment through `INFRA_CONFIG` and `INFRA_PROD_ENV`, for example
`INFRA_CONFIG=infra/staging.sh INFRA_PROD_ENV=infra/staging.prod.env bash infra/10-project.sh` with a staging project. Wiring CI to
deploy that environment is **not** standardised: script 40 writes repository-level variables and pins the Workload Identity
condition to `refs/heads/main`. Propose a design to the human instead of improvising: a separate repository or fork per environment,
or GitHub Environments with environment-scoped variables and their own branch pin.

### D8 — "Sign in with Google"

*Default: off.* Without `GOOGLE_OAUTH_CLIENT_ID` the API answers `/auth/google` with 404 `not_enabled` and the frontend renders no
button. To turn it on follow Human-only step 6, then optionally set `GOOGLE_ALLOWED_HD` (comma-separated Workspace domains that may
sign in) and `GOOGLE_AUTHORITATIVE_ONLY` (accept only `@gmail.com` and Workspace-managed accounts, for which Google is authoritative
about the e-mail address). Details: `05-auth-spec.md`.

### D9 — Budget amounts

*Default:* a 50 USD monthly budget with alerts at 25, 40 and 50 USD (Human-only step 8). Choose real amounts with whoever pays. The
Cloud SQL instance is the dominant fixed cost: it bills while it exists, idle or not; Cloud Run scales to zero.

### Private IP for Cloud SQL (hardening option)

Not the default. Private IP needs a VPC with Private Service Access and a path from Cloud Run into it (Direct VPC egress or a
connector), `DB_IP_TYPE=PRIVATE` for the application, and a way for script 30 and analysts to reach the private address (the proxy
must then run from inside the VPC). The default public IP is protected by `ENCRYPTED_ONLY`, no authorized networks and IAM database
logins, and it keeps the simple workstation workflow.

### Why `gcloud` scripts and not Terraform

There is no state bucket to bootstrap and no extra tool to install; the scripts read like a runbook, are reviewed in pull requests
and are idempotent through existence checks. The price is that there is no `plan` and no drift detection. If the organisation
standardises on Terraform, translate the "Resource names" and "Who may do what" tables one to one into resources; `infra/deploy.sh`
stays, because CI deploys images, not infrastructure.

## Residual risks

State these to the human; they are accepted design trade-offs, not bugs.

- **Push access to `main` is production admin access.** The deployer may deploy the service and all three jobs and may act as the
  runtime identities, including the migrator, which owns the database. Anyone who can merge to `main`, or change the workflow or
  `infra/`, can therefore run code that can read and change production data. Branch protection, required reviews, `CODEOWNERS` for
  `.github/` and `infra/`, and optionally a GitHub Environment with required reviewers on the deploy job are the real control.
- **The Cloud SQL instance has a public IP.** No authorized network is configured, so it accepts connections only through the Cloud SQL
  connectors (the Auth Proxy and the Python Connector), which require the `cloudsql.client` role and TLS; a database login follows
  (an IAM identity, or the `postgres` password, which is random and unknown after script 30). See "Private IP" above.
- **The reset link in Cloud Logging.** `--print-reset-link` writes a single-use, 30-minute URL to the admin job's log, readable by
  everyone who can view the project's logs. The application refuses it once any administrator exists; use it for the first
  administrator only.
- **Budgets alert; they do not cap spend.**
- **The `postgres` password is briefly visible in the local process list.** Script 30 passes the one-time password, and later its
  replacement, to `gcloud sql users set-password --password` (the command offers only that or an interactive prompt). It is on a
  command line for a few seconds and written nowhere else. Run script 30 only on a machine you control, such as your workstation
  or Cloud Shell.
- **The scripts need bash** (Cloud Shell, Linux, macOS, WSL or Git Bash), not PowerShell or cmd. On Windows the downloaded proxy binary
  must be on `PATH` as `cloud-sql-proxy.exe`.

## Out of scope

Multi-region deployment, VPC and private networking, Cloud Armor or a WAF, a custom domain, CDN tuning, queues and Pub/Sub, GKE and
Terraform. Add them as separate, reviewed changes when a requirement appears.
