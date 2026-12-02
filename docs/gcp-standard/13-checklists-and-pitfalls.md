# 13 — Checklists, rehearsals and pitfalls

The last document of the standard. It holds what the others cannot: the commands to run before a conversion is handed over, a way to
rehearse the infrastructure scripts without a cloud, the checks that only a real deployment can answer, and the lessons learned while
the standard was written.

| You are | Read |
|---------|------|
| The coding agent converting an app | "Before hand-off", then the table in "Verify after the first deploy": every row goes into section 10 of the final report as "not run" (`01-conversion-playbook.md`) |
| The human deploying the result | "Verify after the first deploy", once the runbook in `11-iam-and-infra.md` is done |
| A maintainer of the standard | "Rehearsing the infrastructure scripts without a cloud", "Pitfalls and lessons", "Maintaining the standard" |

Unlike the other documents, the commands here use shell variables instead of the sample names (`myapp`, `my-gcp-project`, `us-west1`), so
that they work in a converted project as they stand. "Verify after the first deploy" defines the variables once.

## Before hand-off

Run these from the root of the converted project, in a clean shell, and paste every result into the final report; "all green" is not a
result. The numbers are those of the "Definition of done" in `01-conversion-playbook.md`.

```bash
# 2  Lint: prints "All checks passed!" twice
(cd midtier && ruff check . && ruff check --config ruff.toml ../scripts)

# 3  Mid-tier tests: ends with OK and shows no "skipped="; the phase 2 run of the baseline gives the expected count
(cd midtier && python -m unittest discover -s tests -t . -v)

# 4  Frontend: the build, then the browser tests with exactly one skipped ("Firebase Hosting sends the security headers")
(cd frontend && npm run build && npm test)

# 5  Scripts: the permission preflight, the workflow policy and the rename tool (two rename tests skip, depending on the system)
python3 -m unittest discover -s scripts -v

# 6  Deployment files: "valid:" and the file name, then silence from the next three (or "not installed", reported as such)
bash infra/deploy.sh validate
bash -n infra/*.sh
shellcheck infra/*.sh
actionlint

# 9  No sample names left: both print nothing (git grep also exits 1)
git grep -n -I -e myapp -e MyApp -e my-gcp-project -- . ':!docs/gcp-standard' ':!scripts/rename_app.py' ':!scripts/test_rename_app.py'
git ls-files | grep -Ei 'myapp|my-gcp-project'

# 14  The source is unchanged: both print what they printed in phase 0
git -C SOURCE_PATH rev-parse HEAD
git -C SOURCE_PATH status --short
```

Items 1, 7, 8, 10 to 13 and 15 are not single commands; the playbook says what to look at. Name the versions the suites ran on
(Python, Node, npm, PostgreSQL, ruff, Playwright, shellcheck, actionlint) in section 3 of the report. Production and CI use PostgreSQL 18; if
the local suite ran on another major version, say so, because a failure that appears only in CI is most likely that difference.

Nothing below "Verify after the first deploy" can be run by the agent (CV-5). Copy its summary table into section 10 of the report with
every status left at "not run", and add one line per variance that changes what an item would show.

## Rehearsing the infrastructure scripts without a cloud

A conversion agent never runs scripts 10 to 60, `deploy.sh release` or the deploy job against a real project (CV-5). It can still test what
does not depend on the cloud (the order of the calls, the flags, the quoting and the failure handling) by putting a stand-in `gcloud`
first on the `PATH`, and then check every recorded call against the real `gcloud` parser, which rejects an unknown flag or a missing
argument without any account. Do this whenever a change touches `infra/` or a `run:` block of the workflow; it is how the scripts were
tested while this standard was written. Nothing needs a network, an account or a project.

Save the stand-in as `stubs/gcloud` in a temporary directory outside the repository and make it executable:

```bash
#!/usr/bin/env bash
# Stand-in for gcloud: records the call, answers the few questions the script asks, and can be told to fail.
printf '%q ' "$@" >>"${STUB_LOG:?set STUB_LOG}"
echo >>"${STUB_LOG}"
case "$*" in
  *"${STUB_FAIL_ON:-@@never@@}"*) echo "stub: injected failure" >&2; exit 1 ;;
  "config get-value account") echo "tester@example.com" ;;
  "run services describe"*) echo "https://api-abc123-uw.a.run.app" ;;
esac
```

Then release against it. The first block is only for a project that still has the sample names (the baseline as extracted): `lib.sh`
refuses the sample project id and `deploy.sh validate` refuses a `prod.env` that still holds it, so the scripts are pointed at throw-away
copies with another project id. In a renamed project skip it.

```bash
work="$(mktemp -d)"                                     # holds the stub directory and the call log
mkdir -p "${work}/stubs"                                # put the stand-in above here, as "${work}/stubs/gcloud"
sed 's/my-gcp-project/demo-project-1/g' infra/config.sh >"${work}/config.sh"
sed 's/my-gcp-project/demo-project-1/g' infra/prod.env >"${work}/prod.env"
export INFRA_CONFIG="${work}/config.sh" INFRA_PROD_ENV="${work}/prod.env"
```

```bash
export STUB_LOG="${work}/calls.log"
source "${INFRA_CONFIG:-infra/config.sh}"
DIGEST="${REGION}-docker.pkg.dev/${PROJECT_ID}/${APP}-images/${APP}-api@sha256:$(printf '0%.0s' {1..64})"

# 1. The happy path: the calls must come in the order of the release
: >"${STUB_LOG}"
PATH="${work}/stubs:${PATH}" bash infra/deploy.sh release "${DIGEST}"
grep -n -E '^run (deploy|jobs execute|jobs deploy|services update-traffic)' "${STUB_LOG}" | cut -c1-110

# 2. A failed migration must stop the release before any API revision is deployed
: >"${STUB_LOG}"
PATH="${work}/stubs:${PATH}" STUB_FAIL_ON='run jobs execute' bash infra/deploy.sh release "${DIGEST}"; echo "exit=$?"
grep -c -E '^run deploy ' "${STUB_LOG}"
```

Pass when, in the first run, the matching calls appear in this order: `run jobs deploy` for the migrate job, `run jobs execute` for it
(with `--wait`), `run deploy` for the API, `run services update-traffic` with `--to-latest`, then `run jobs deploy` for the worker and for
the admin job. In the second run the exit status is 1, the `ERROR:` line says the migration failed and where to read its log, and the
count of `run deploy` calls is 0.

Finally, replay every recorded call against the real parser. Make sure the real `gcloud` is the first on the `PATH`, not the stub
directory. With an empty configuration directory there is no account, so a call that parses ends with "You do not currently have an
active account selected" before it can touch anything:

```bash
: >"${STUB_LOG}"
PATH="${work}/stubs:${PATH}" bash infra/deploy.sh release "${DIGEST}" >/dev/null
export CLOUDSDK_CONFIG="$(mktemp -d)" CLOUDSDK_CORE_DISABLE_PROMPTS=1 CLOUDSDK_CORE_PROJECT=probe-project-1
while IFS= read -r call; do
  out="$(eval "gcloud ${call}" 2>&1 </dev/null)" || true
  case "${out}" in
    *"do not currently have an active account"*) echo "parsed ok : ${call:0:90}" ;;
    *) echo "CHECK      : ${call:0:90}"; echo "${out}" | head -n 3 ;;
  esac
done <"${STUB_LOG}"
```

Every line must say `parsed ok`. A `CHECK` line quotes the parser's complaint (`unrecognized arguments`, `expected one argument`, a missing
required flag): fix the script. This proves flag names, arities, required flags and the `^|^` list syntax. It cannot prove values, that a
resource exists, permissions, propagation delays, quotas or an organisation policy; those are the job of "Verify after the first deploy".

Scripts 10 to 60 need more. Set `ASSUME_YES=1`, and put stand-ins for `gh`, `psql`, `pg_isready`, `cloud-sql-proxy`, `openssl` and `sleep`
(instant) on the `PATH` as well. Let the stand-in `gcloud` answer the existence checks with an exit status, so that both the "create" and
the "already exists" branches run, then try at least these scenarios and replay each log as above:

- a fresh run (nothing exists) and an immediate second run (everything exists: no `created` line, no `WARNING:`);
- a partial state (for example, the instance exists but the database does not);
- the public-access grant of script 50 denied (the message names decision D5);
- the Nth call failing, for each N (the script stops, and nothing after the failure ran).

To exercise a `run:` block of the workflow, paste its text into a file and run it with `bash --noprofile --norc -eo pipefail FILE`, the shell
GitHub uses, with stand-ins for `docker`, `gcloud` and `curl` first on the `PATH`. That is how the quoting of the image digest, the URL
pattern and the skip guard were exercised.

Conversion agents run this rehearsal only for the files they changed, and they do not ship the stand-ins in the target repository. A
maintainer of the standard re-runs it for every change to `infra/` and records that in the change.

## Verify after the first deploy

These are human-run checks against the real project, after runbook steps 0–10 in `11-iam-and-infra.md`. They can incur charges,
send real e-mail, consume rate limits or change production state. Read each "Before you run it" note first. Do not paste credentials,
passwords, tokens, reset links or full e-mail addresses into the evidence record.

Create an evidence record in the project (or the team's approved ticket system), not in this standard:

````markdown
# First-deploy verification

Date/time and timezone:
Target commit:
Project / region:
Operator:

For each item: command or action; redacted output; pass/fail; follow-up and owner.
Do not include credentials, tokens, reset links, full e-mail addresses or request bodies.
````

In the Bash shell used for the runbook, set the shared variables below. `infra/config.sh` contains assignments and is safe to source.
Do not source `infra/prod.env`: its `EMAIL_FROM` value contains a space and angle brackets. The `url` command prints only the API URL.
Export values for any uppercase placeholders used later (for example `RUN_ID`, `OLD_REVISION`, `TESTER_EMAIL`,
`BILLING_ACCOUNT_ID`, `PROJECT_NUMBER`, and `REPO_ID`) before running that item's commands.

```bash
source infra/config.sh
export CLOUDSDK_CORE_PROJECT="${PROJECT_ID}"
DB_NAME="${APP}_db"
API_SERVICE="${APP}-api"
SMTP_SECRET="${APP}-smtp-password"
SCHEDULER_JOB="${APP}-purge"
API_URL="$(bash infra/deploy.sh url)"
SITE_URL="$(grep -E '^APP_BASE_URL=' infra/prod.env | cut -d= -f2-)"
```

| ID | Check | Needs | Status |
|----|-------|-------|--------|
| V1 | First CI run green on real runners | CI deploy to `main` | not run |
| V2 | WIF pinned, no JSON key | GitHub and IAM access | not run |
| V3 | Secret attachments survive a CI deploy | SMTP secret already attached | not run |
| V4 | Cloud SQL instance settings | Cloud SQL read access | not run |
| V5 | IAM DB users | Cloud SQL read access | not run |
| V6 | Role membership | Database bootstrap completed | not run |
| V7 | Migration job | CI deploy completed | not run |
| V8 | `/health/db` proves IAM DB auth | API and Cloud SQL live | not run |
| V9 | Public access / docs off / D5 | API live; decision D5 known | not run |
| V10 | Real client address (Mode A) | API live; can spend one rate-limit window | not run |
| V11 | Cold start + Argon2 under concurrency | Verified test accounts and API live | not run |
| V12 | Manual-rollback rehearsal | A safe maintenance window and named prior revision | not run |
| V13 | Worker + Scheduler + DB privileges | Worker and Scheduler live | not run |
| V14 | Structured logs | At least one API and job execution | not run |
| V15 | Default Hosting site exists | Firebase project and CI deploy | not run |
| V16 | The live site: smoke test and headers | Live Hosting site and API | not run |
| V17 | CORS | API live | not run |
| V18 | Mail over STARTTLS 587 | SMTP configured and DNS authenticated | not run |
| V19 | Auth journey + breached-password probe | Tester inbox and live app | not run |
| V20 | Google sign-in | D8 enabled, or endpoint deliberately disabled | not run |
| V21 | Secret rotation | SMTP works; rollback window considered | not run |
| V22 | PITR clone rehearsal | Backup/PITR available; clone budget and cleanup | not run |
| V23 | Branch protection | GitHub repository admin | not run |
| V24 | Budget | Billing-account access | not run |
| V25 | Cookie mode (Mode B) only | Mode B implemented and explicitly selected | not run |

### Pipeline

#### V1 — First CI run green on real runners

**Run**

```bash
gh run list --workflow "CI and deploy" --branch main --limit 3
gh run view "${RUN_ID}" --json conclusion,jobs --jq '.conclusion, (.jobs[] | "\(.name): \(.conclusion)")'
gh run view "${RUN_ID}" --json jobs --jq '.jobs[] | select(.name=="deploy") | .steps[] | "\(.number) \(.name): \(.conclusion)"'
gh run view "${RUN_ID}" --log | grep -E 'Ran [0-9]+ tests|skipped='
```

**Pass when:** the conclusion is `success`; jobs `check` and `deploy` succeed; every deploy step succeeds in the documented order; the
mid-tier test result has no `skipped=`; and the scripts suite's single platform-dependent skip is expected. The step "Check the API and
its database connection" passes both `/health` and `/health/db`. A pull-request run runs only `check`; `deploy` being skipped there is
correct. **If it fails:** start with the first failed step and `12-cicd.md`, "When something fails". A test failure only on the real
runner may be PostgreSQL 18 versus the local test server; fix the code or test, never lower the production image version. **Evidence:**
run URL, commit, job/step conclusions and exact test summary.

#### V2 — WIF pinned, no JSON key

**Run**

```bash
gcloud iam workload-identity-pools providers describe github \
  --workload-identity-pool="${APP}-github" --location=global \
  --format='value(attributeCondition)'
gcloud iam service-accounts get-iam-policy "${APP}-deployer@${PROJECT_ID}.iam.gserviceaccount.com"
gh variable list
gh secret list
```

**Pass when:** the provider condition restricts `repository_id`, `repository_owner_id`, `refs/heads/main`, and `push` or
`workflow_dispatch`; the deployer service-account policy grants `roles/iam.workloadIdentityUser` only to the intended repository-id
principal set; GitHub variables include `WIF_PROVIDER` and `DEPLOYER_SA`; and no service-account JSON key exists in repository secrets
or files. **If it fails:** re-run `infra/40-github-wif.sh` as repository admin and investigate unexpected bindings before deploying.
**Evidence:** redacted provider condition, relevant policy binding, variable names and empty/expected secret listing. See
`11-iam-and-infra.md`, script 40.

#### V3 — Secret attachments survive a CI deploy

**Run**

```bash
gcloud run services describe "${API_SERVICE}" --region "${REGION}" --format yaml |
  grep -B2 -A6 'name: SMTP_PASSWORD'
gcloud run jobs describe "${APP}-admin" --region "${REGION}" --format yaml |
  grep -B2 -A6 'name: SMTP_PASSWORD'
```

**Pass when:** both workloads show a `valueFrom.secretKeyRef` referencing `${SMTP_SECRET}` and a numbered version; the API's
non-secret environment values match `infra/prod.env`. Do not display or retrieve the secret value. **If it fails:** run script 60 and
check the deploy output; `--set-env-vars` replaces plain variables but does not remove secret-backed variables.
**Evidence:** redact all values other than the secret name and version number.

### Database

#### V4 — Cloud SQL instance settings

**Run**

```bash
gcloud sql instances describe "${DB_INSTANCE}" --format='yaml(state,databaseVersion,settings.tier,settings.edition,settings.deletionProtectionEnabled,settings.ipConfiguration,settings.backupConfiguration)'
gcloud sql instances describe "${DB_INSTANCE}" --flatten='settings.databaseFlags[]' \
  --filter='settings.databaseFlags.name=cloudsql.iam_authentication' \
  --format='value(settings.databaseFlags.value)'
```

**Pass when:** state is `RUNNABLE`, version `POSTGRES_18`, tier and edition match decisions D2/D6 and `config.sh` (baseline:
`db-g1-small`, `ENTERPRISE`), deletion protection is on, SSL mode is `ENCRYPTED_ONLY` (or the older API representation is
`requireSsl: true`), there are no authorized networks, and backups plus PITR are enabled. The IAM-auth flag is `on`. Re-running script
20 leaves existing settings unchanged. **If it fails:** do not assume script 20 updated an existing instance; repair settings under
the agreed D6 plan. Cloud SQL rejects unsupported version/tier/edition combinations at creation.
**Evidence:** describe output with IPs and unrelated identifiers redacted.

#### V5 — IAM DB users

**Run**

```bash
gcloud sql users list --instance="${DB_INSTANCE}" --format='table(name,type)'
```

**Pass when:** `postgres` is `BUILT_IN`, and the three IAM service-account users `${APP}-api@${PROJECT_ID}.iam`,
`${APP}-worker@${PROJECT_ID}.iam`, and `${APP}-migrator@${PROJECT_ID}.iam` are `CLOUD_IAM_SERVICE_ACCOUNT`.
**If it fails:** run `bash infra/20-cloud-sql.sh` and inspect the IAM-auth flag in V4.
**Evidence:** table output with project-specific identity values redacted if required by policy.

#### V6 — Role membership

**Run:** inspect the final membership table printed by `bash infra/30-db-bootstrap.sh` (do not rerun it merely to collect evidence).
The table must include `${APP}_owner` granted to `${APP}-migrator@${PROJECT_ID}.iam` and `postgres`, and `${APP}_rw` granted to
`${APP}-api@${PROJECT_ID}.iam` and `${APP}-worker@${PROJECT_ID}.iam`.

**Pass when:** all four expected rows are present and the notice that an IAM DB user does not exist is absent. The bootstrap rotates
the `postgres` password at exit; never copy it into evidence. **If it fails:** check V5, then have an authorised operator rerun script
30 and record its output. **Evidence:** role/member rows only. See `04-backend-postgres.md` and script 30.

#### V7 — Migration job

**Run**

```bash
gcloud run jobs executions list --job="${APP}-migrate" --region="${REGION}" --limit=3
gcloud logging read "resource.type=\"cloud_run_job\" AND resource.labels.job_name=\"${APP}-migrate\" AND jsonPayload.message:\"migrations complete\"" \
  --limit=3 --freshness=1d --format='value(timestamp,jsonPayload.message)'
```

**Pass when:** the latest execution succeeded and the log says `migrations complete; newly applied: ...` or `migrations complete; newly
applied: none`. The initial baseline lists `001_schemas_and_defaults.sql`, `002_auth.sql`, and `003_example_notes.sql`.
**If it fails:** use the migration job's `jsonPayload.message` and `jsonPayload.exception`; don't edit an applied migration.
**Evidence:** execution status and migration names, with no secrets.

#### V8 — `/health/db` proves IAM DB auth

**Run**

```bash
curl -sS -w '\n%{http_code}\n' "${API_URL}/health/db"
```

**Pass when:** the body is `{"status":"ok"}` and status is 200. Production rejects `DATABASE_URL`; the API connects through the
Cloud SQL Python Connector using its IAM identity, so this check demonstrates that deployed path.
**If it fails:** a 503 `{"status":"unavailable"}` points to the instance flag, V5 users, `roles/cloudsql.client`,
`roles/cloudsql.instanceUser`, `INSTANCE_CONNECTION_NAME`, or the SQL Admin API. Check the revision logs for the exact database
error. **Evidence:** response body/status and timestamp.

### Cloud Run

#### V9 — Public access / docs off / D5

**Run**

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "${API_URL}/health"
curl -sS -o /dev/null -w '%{http_code}\n' "${API_URL}/docs"
curl -sS -o /dev/null -w '%{http_code}\n' "${API_URL}/openapi.json"
gcloud run services describe "${API_SERVICE}" --region="${REGION}" --format='yaml(status.url,status.traffic)'
```

**Pass when:** `/health` is 200; `/docs` and `/openapi.json` are 404; the CI health check can call the service without Google
credentials. This proves public access after `deploy.sh api`. If D5 uses `--no-invoker-iam-check`, that setting remains effective
after a later API deploy. **If it fails:** an HTTP 403 is an invoker/IAM or organisation-policy issue; see D5 in
`11-iam-and-infra.md`. **Evidence:** status codes and service traffic only.

#### V10 — Real client address (Mode A)

**Before you run it:** this sends 61 failed login requests to the production API using unique forged left-hand
`X-Forwarded-For` values, consumes the tester's `login_ip` limit for up to five minutes, and may trigger alerts. Use a test address
only; do not use a real person's account or password.

**Run:** send 61 unauthenticated `POST ${API_URL}/auth/login` requests, each with a different
`X-Forwarded-For: 198.51.100.N` and a unique syntactically valid e-mail address. Send JSON `{"email":"...","password":"not-a-real-password"}`.

**Pass when:** a response is 429 with code `rate_limited` and `Retry-After`; the forged left-hand address did not grant 61 attempts.
The Mode A setting is `TRUSTED_PROXY_HOPS=1`, which selects the last forwarded address (Cloud Run's real client address). If all 61
are 401, investigate the forwarded chain before exposing the service further. **Mode B** uses two trusted hops and has its own check
under V25. **Evidence:** request count, status counts and `Retry-After`; redact all e-mails and headers. See
`05-auth-spec.md`, client-address rules.

#### V11 — Cold start + Argon2 under concurrency

**Before you run it:** use a dedicated test user; this produces real authentication traffic. Check the Cloud Run memory limit and
concurrency from the deployed revision first.

**Run:** record a cold `POST /auth/login` latency with `curl -w '%{time_total}'`; then issue 20 parallel logins for a known test
account, for example with `seq 1 20 | xargs -P 20 ...` and a request body stored in a temporary file with restrictive permissions.
Delete the file immediately; never put the password in shell history or evidence. Check API logs for out-of-memory events and
`RESOURCE_EXHAUSTED`/container restarts.

**Pass when:** all expected requests complete without a restart or memory-limit event and the observed latency is acceptable to the
team. Argon2 uses about 19 MiB per hash and the executor has two workers; allow for Python, database and request memory within the
baseline 512 MiB. Verify the total connection budget remains
`API_MAX_INSTANCES × DB_POOL_MAX ≤ 0.8 × max_connections` (DB-11). No universal latency threshold is asserted here: record the
observed value and the team's acceptance target. **If it fails:** reduce concurrency/instances only with the human's approval, or
choose a larger tier/memory plan; do not weaken password hashing. **Evidence:** latency, request outcome counts and resource events,
without credentials.

#### V12 — Manual-rollback rehearsal

**Before you run it:** only perform a traffic change in an approved maintenance window, with a known healthy revision and an operator
ready to restore latest traffic immediately. Never use a made-up revision.

**Run**

```bash
gcloud run revisions list --service="${API_SERVICE}" --region="${REGION}" --limit=5
gcloud run services update-traffic "${API_SERVICE}" --region="${REGION}" --to-revisions="${OLD_REVISION}=100"
# Restore the normal latest revision immediately after checking the rollback:
gcloud run services update-traffic "${API_SERVICE}" --region="${REGION}" --to-latest
gcloud run services describe "${API_SERVICE}" --region="${REGION}" --format='yaml(status.traffic)'
```

**Pass when:** the chosen old revision gets 100% during the rehearsal, then the service returns to the newest revision at 100%;
`status.traffic` shows `latestRevision: true`, `percent: 100`. A rollback changes traffic, not the database schema.
**If it fails:** restore traffic to latest and follow `12-cicd.md`, "Rolling back". The deploy script includes `--to-latest` because
Cloud Run otherwise preserves a manual traffic pin on subsequent releases. **Evidence:** redacted revision names, traffic before,
during and after, and timestamps.

#### V13 — Worker + Scheduler + DB privileges

**Before you run it:** the worker purge is production data mutation. Confirm the retention policy and that running it now is
acceptable.

**Run**

```bash
gcloud run jobs execute "${APP}-worker" --region="${REGION}" --wait
gcloud scheduler jobs run "${SCHEDULER_JOB}" --location="${SCHEDULER_LOCATION}"
gcloud run jobs executions list --job="${APP}-worker" --region="${REGION}" --limit=2
gcloud logging read "resource.type=\"cloud_run_job\" AND resource.labels.job_name=\"${APP}-worker\" AND jsonPayload.message:\"purge complete\"" \
  --limit=3 --freshness=1d --format='value(timestamp,jsonPayload.message)'
```

**Pass when:** the direct worker execution succeeds, the Scheduler invocation is accepted, and a successful worker log reports
`purge complete` with counts for sessions, e-mail tokens, rate-limit hits, audit logs and (when verification is required) unverified
users. This exercises the worker IAM identity and its database privileges. **If it fails:** inspect the latest worker execution and
logs; confirm Scheduler's service account can invoke only the worker job and check the `_rw` grants from V6.
**Evidence:** execution IDs/status and the counts, without account data.

#### V14 — Structured logs

**Run**

```bash
gcloud logging read "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${API_SERVICE}\"" \
  --limit=5 --freshness=1d --format='json'
gcloud logging read "resource.type=\"cloud_run_job\" AND resource.labels.job_name=\"${APP}-worker\"" \
  --limit=5 --freshness=1d --format='json'
```

**Pass when:** application entries have structured severity and message fields, traces where applicable, and no password, token,
reset link, full request body or full e-mail address. JSON application text is in `jsonPayload.message`, not `textPayload`;
tracebacks are in `jsonPayload.exception`. **If it fails:** correct logging in the application and review permissions for log access.
The bootstrap reset-link mode is a deliberate exception and must be treated as a credential. **Evidence:** redact identifiers and
personal data; include only representative field names and safe messages.

### Hosting and frontend

#### V15 — Default Hosting site exists

**Run**

```bash
npx --yes firebase-tools@15.33.0 hosting:sites:list --project "${PROJECT_ID}"
```

Also confirm the workflow's "Deploy the frontend to Firebase Hosting" step succeeded on the real CI run. The human-only setup used
`projects:addfirebase`; this check establishes whether it created the default site automatically. **Pass when:** the default site id
equals `${PROJECT_ID}` and CI deployed Hosting successfully. **If it fails:** create the default site as described in
`11-iam-and-infra.md`, "Human-only steps", then correct the site/base URL only through the agreed configuration. **Evidence:** site
id and CI step result.

#### V16 — The live site: smoke test and headers

**Run:** confirm the CI "Smoke-test the live site" step is green. From a workstation with the deployed site reachable:

```bash
cd frontend
E2E_BASE_URL="${SITE_URL}" E2E_API_URL="${API_URL}" npx playwright test
cd ..
curl -sI "${SITE_URL}/"
curl -sI "${SITE_URL}/login"
curl -sI "${SITE_URL}/index.html"
ASSET="$(curl -s "${SITE_URL}/" | grep -o '/assets/[^"]*\.js' | head -n 1)"
test -n "${ASSET}"
curl -sI "${SITE_URL}${ASSET}"
```

**Pass when:** Playwright reports four passed and zero skipped; the HTML document at `/`, `/login` and `/index.html` has
`cache-control: no-cache`; the hashed asset under `/assets/` has
`cache-control: public, max-age=31536000, immutable`. Also confirm CSP contains the deployed API origin (not
`__API_ORIGIN__`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`,
`Permissions-Policy`, and `Cross-Origin-Opener-Policy: same-origin-allow-popups`.

**If it fails:** if assets have `no-cache`, production may apply the earlier matching rule; swap header rule order in
`firebase.json` and re-check. If `/`, `/login` or `/index.html` has the Hosting default `max-age=3600`, the catch-all header is not
matching. The Windows Hosting emulator does not apply custom headers due to a path-matching quirk; do not treat its result as
production evidence. A missing hashed asset may be served by the SPA fallback as HTML with status 200; if using lazy-loaded routes,
consider a separate asset-not-found rule. **Evidence:** four test counts and the six relevant response header sets, without cookies.

#### V17 — CORS

**Run**

```bash
curl -sI -H 'Origin: https://evil.example' "${API_URL}/health"
curl -sI -H "Origin: ${SITE_URL}" "${API_URL}/health"
```

**Pass when:** the disallowed origin has no `access-control-allow-origin`, while the configured site origin is allowed. The
application uses bearer authorization and does not allow credentials in CORS. **If it fails:** check `CORS_ORIGINS` in
`infra/prod.env` and the API's CORS middleware; merge a correction rather than editing the live service.
**Evidence:** allowed/disallowed origin result and relevant CORS headers only.

### Authentication and mail

#### V18 — Mail over STARTTLS 587

**Before you run it:** confirm the sending domain's SPF, DKIM and DMARC records and that the mail provider permits the configured
sender. The test sends an actual message.

**Run:** `bash infra/create-admin.sh "${TESTER_EMAIL}"` (omit `--print-reset-link` when mail should work). Check the recipient's
inbox, spam folder, link host and expiration. Confirm provider-side message details show SPF, DKIM and DMARC pass.

**Pass when:** the e-mail arrives, its link uses `APP_BASE_URL`, and setting a password succeeds. The sender is STARTTLS-only on
port 587 (or 2525); implicit-TLS 465 is unsupported and Google Cloud blocks outbound port 25. **If it fails:** inspect SMTP
configuration and provider delivery records; until mail works, the human may use `--print-reset-link` for the first administrator
only, remembering that project log viewers can read it. **Evidence:** delivery timestamp and authentication pass/fail, never the
message body or link.

#### V19 — Auth journey + breached-password probe

**Before you run it:** use an address controlled by the tester. Registration, verification, login, logout and reset send mail and
create account records. The breached-password probe intentionally makes a rejected registration request.

**Run:** through the live site, register, verify the e-mail, log in, use a protected feature, log out, request a password reset and
complete it. Separately send `POST ${API_URL}/auth/register` with
`{"email":"<tester address>","password":"passwordpassword"}`.

**Pass when:** the full user journey works, and the known breached password is rejected with HTTP 422 and code
`breached_password`. This also exercises API database access as `${APP}-api` and the expected `_rw` privileges.
**If it fails:** if the probe returns 202, the Cloud Run service may not be able to reach `api.pwnedpasswords.com`; the check fails
open by design, so fix egress and repeat. Do not weaken the policy. **Evidence:** journey stages, status/code only, no address,
password, token or e-mail content.

#### V20 — Google sign-in

If decision D8 is enabled, sign in through Google using a test identity and verify that the resulting account maps to the expected
application user and roles. Confirm only the intended production OAuth client and authorized origins are in use.

If D8 is off, send `POST ${API_URL}/auth/google` with a syntactically valid body and confirm HTTP 404, code `not_enabled`.
**Pass when:** the enabled sign-in succeeds without granting application permissions based solely on client-supplied data, or the
disabled endpoint explicitly returns `not_enabled`. **If it fails:** check OAuth audience/client id, authorized origins and Google
consent-screen status (D8). **Evidence:** enabled/disabled result and safe status/code; never record an ID token.

#### V21 — Secret rotation

**Before you run it:** rotation creates a new revision and changes the admin job's secret pin. Confirm SMTP works and that you have
considered whether any revision still needs the old version for rollback.

**Run:** re-run `bash infra/60-smtp-secret.sh`, then:

```bash
gcloud secrets versions list "${SMTP_SECRET}"
gcloud run services describe "${API_SERVICE}" --region="${REGION}" --format yaml |
  grep -B2 -A6 'name: SMTP_PASSWORD'
gcloud run jobs describe "${APP}-admin" --region="${REGION}" --format yaml |
  grep -B2 -A6 'name: SMTP_PASSWORD'
```

Send a test e-mail. Only after confirming the new version works and old revisions no longer need it, disable the old version:

```bash
gcloud secrets versions disable "${OLD_VERSION}" --secret="${SMTP_SECRET}"
```

**Pass when:** new version pins appear on both workloads and a real message is delivered. **If it fails:** keep the old version
enabled, restore the previous pin through script 60, and investigate before disabling anything. **Evidence:** version numbers,
revision/job state and delivery result; no secret values.

### Governance

#### V22 — PITR clone rehearsal

**Before you run it:** cloning creates a billable Cloud SQL instance and requires a valid recovery timestamp after the first backup.
Choose a unique `${DB_INSTANCE}-rehearsal` name and arrange cleanup. Do not point production at the clone.

**Run**

```bash
gcloud sql instances clone "${DB_INSTANCE}" "${DB_INSTANCE}-rehearsal" --point-in-time="${PITR_TIME}"
gcloud sql instances describe "${DB_INSTANCE}-rehearsal" \
  --format='yaml(state,databaseVersion,settings.databaseFlags,settings.deletionProtectionEnabled)'
gcloud sql users list --instance="${DB_INSTANCE}-rehearsal" --format='table(name,type)'
```

Confirm the restored database has the expected schema and a known record at the chosen point in time using the approved secure
connection method. Do not include production data in the evidence record. **Pass when:** clone reaches `RUNNABLE`, expected data
is present, IAM-auth settings/users are available or have a documented repair plan, and the recovery time meets the team's
objective. **If it fails:** do not switch production; use `11-iam-and-infra.md`, "Back up and restore", and keep the original
instance untouched. After the rehearsal, remove the clone only after disabling inherited deletion protection if needed. Instance
names can remain unavailable for about a week after deletion. **Evidence:** timestamps, restore point, readiness and cleanup.

#### V23 — Branch protection

**Run**

```bash
gh api "repos/${GITHUB_REPO}/branches/main/protection" --jq '{required_status_checks: .required_status_checks.contexts, enforce_admins: .enforce_admins.enabled, required_pull_request_reviews: .required_pull_request_reviews, restrictions: .restrictions}'
```

Also inspect `.github/CODEOWNERS` and confirm entries require owner review for `.github/` and `infra/`.
**Pass when:** `check` is required, pull requests are required, direct/force pushes are restricted, and the designated owner review
applies to deployment and infrastructure files. **If it fails:** configure protection as a repository admin; a push to `main` is
production deployment authority. **Evidence:** redacted policy fields and CODEOWNERS paths.

#### V24 — Budget

**Run**

```bash
gcloud billing budgets list --billing-account="${BILLING_ACCOUNT_ID}"
```

**Pass when:** the project has the human-approved monthly budget (baseline D9: 50 USD) and alerts at 50%, 80% and 100%.
**If it fails:** ask a billing-account administrator to create or correct it. Budgets alert; they do not cap spending.
**Evidence:** budget name, amount, thresholds and project filter.

#### V25 — Cookie mode (Mode B) only

Skip this item entirely in the default bearer-token mode. Mode B is a specification only until implemented and tested; do not claim
it is supported just because this checklist exists.

**Run**

```bash
curl -sI "${SITE_URL}/api/auth/me"
curl -sS -o /dev/null -w '%{http_code}\n' "${SITE_URL}/api/auth/me"
```

Then complete login, protected-page navigation and logout through the Hosting origin in a browser. Inspect DevTools to confirm the
`__session` cookie is `HttpOnly`, `Secure`, `SameSite=Strict`, scoped to `/`, and not exposed to JavaScript. **Pass when:** the
unauthenticated `/api/auth/me` request returns the expected 401 error envelope; its response has `cache-control: no-store`; login
sets the cookie and logout clears it; Hosting forwards the full `/api/...` path to Cloud Run; request rate limits use two trusted
proxy hops; and the rewrite deploy succeeds with only the deployer's resource-scoped `run.developer` role (D5 public access still
applies). The `/api/**` no-store header rule must follow the catch-all `no-cache` rule.

**If it fails:** check the `/api/**` rewrite precedes the SPA fallback, the `/api/**` header rule follows the catch-all, cookie
attributes and CSRF guard are correct, and `TRUSTED_PROXY_HOPS=2`. A failed rewrite deployment is a permissions or supported-region
issue, not a reason to grant project-wide owner access. **Evidence:** status, cache-control, safe cookie attributes (never its
value), browser journey and deploy result. See `05-auth-spec.md`, section 8.2.

## Pitfalls and lessons

These are verified constraints of this baseline or findings from its validation. They are not invitations to copy old application
code blindly.

### Architecture and security

- **The names of the tiers are easy to misread.** In the reference app, `backend/` is the FastAPI service and `backend-db/` is the
  database. In this standard, `midtier/` is FastAPI and `backend/` is the database. Follow the standard's tree, not the reference
  folder names.
- **Keep the two permission planes separate.** Application users, sessions and roles live in PostgreSQL and are checked by FastAPI.
  Google IAM controls infrastructure and Cloud SQL connection identity. A Cloud Run IAM identity is not an application user.
- **Do not copy the reference app's weak authentication.** Shared PINs, `localStorage` auth flags, in-memory throttles and test-only
  login bypasses are not substitutes for the database-backed auth spec.
- **Do not commit discovered credentials.** The reference repository has a tracked database-notes file and presentation containing
  a Cloud SQL superuser password and public IP. Never reproduce values; alert the owner to rotate credentials and scrub repository
  history. A public IP should not be turned into an authorized network rule.
- **SMTP is STARTTLS, not implicit TLS.** The baseline sender supports port 587 or 2525; not port 465. Google Cloud blocks outbound
  port 25.
- **Reset links in logs are credentials.** `--print-reset-link` is single-use, short-lived, and only for first-admin bootstrap; log
  viewers can read it. Never copy it into reports or tickets.
- **HIBP checking fails open on network failure.** The range API uses k-anonymity and padding, but a Cloud Run egress failure logs a
  warning and allows registration. V19 checks reachability; it does not change this availability trade-off.

### Runtime and framework behaviour

- **One image, several run modes.** The API service and migrate, worker and admin jobs use the same image but different commands and
  service identities. Keep the image and configuration coherent across all of them.
- **Cloud Run's filesystem is ephemeral.** Do not store user uploads, sessions or durable state in local files.
- **FastAPI 0.165 and later can wrap included routers in opaque route contexts.** Route-inventory tests should traverse
  `iter_route_contexts`, as in `10-testing.md`, rather than assume every `app.routes` entry is an `APIRoute`.
- **asyncpg pool release does not reset `SET ROLE`.** The migration runner owns and closes its pool; do not return a connection
  after changing role to a shared pool.
- **Uvicorn's SIGTERM behaviour can skip Python `atexit` hooks.** The local browser-test runner requests SIGINT for clean teardown;
  its Windows cleanup limitation is documented in `02-frontend.md`.
- **Argon2 consumes memory under concurrency.** The baseline uses 19,456 KiB per hash, two worker threads and 512 MiB Cloud Run
  memory. Recalculate before raising concurrency or instance counts.
- **Sass no longer accepts `mixed-decls` as a useful silence flag.** Sass 1.108 reports it obsolete; do not add it to suppress
  warnings.
- **A newer Node/npm may print the npm 11 `allow-scripts` warning for `@parcel/watcher`.** It is benign in the validated setup; do
  not add a package or alter lifecycle policy solely to silence it.
- **Python's `$` regex anchor can match before a trailing newline.** Use `fullmatch` for whole-value validation.
- **CI runs scripts tests with a bare Python interpreter.** Keep `scripts/` tests standard-library-only.
- **Keep Python source lines comfortably below Ruff's 110-column limit.** Renaming a sample slug/project/display name can lengthen
  lines; retain at least 11 columns of headroom in lines containing replaceable names.

### Hosting, deployment and tooling

- **Hosting headers match the requested path before rewrites.** The SPA document is requested at `/` and deep links, not only
  `/index.html`; therefore `Cache-Control: no-cache` belongs on the catch-all header rule. The later `/assets/**` rule gives hashed
  assets a one-year immutable cache. Production rule precedence is checked by V16.
- **The Windows Hosting emulator may ignore custom headers.** A Windows path-normalisation interaction in the emulator's glob
  matcher prevents reliable header matching. Validate header rules against its POSIX reference matcher or, for deployed behaviour,
  use V16; do not treat the Windows emulator as production evidence.
- **A missing hashed asset may hit the SPA fallback.** With the baseline rewrites it can return HTML with status 200 and the
  immutable asset header. This matters if routes later use lazy-loaded chunks; add and test a deliberate asset-miss rule then.
- **A Hosting rewrite forwards only `__session` cookies and has a 60-second limit.** Mode B depends on those constraints; it does
  not make the API private or bypass the public Cloud Run service.
- **A manual Cloud Run rollback pins traffic.** `deploy.sh api` must finish with `--to-latest`, or a later deployment may remain
  pinned to the old revision.
- **`--set-env-vars` replaces ordinary variables, not Secret Manager references.** A removed `prod.env` key disappears on the
  next deployment; secret-backed variables remain until explicitly changed.
- **Cloud SQL instance names and Workload Identity pool IDs remain reserved after deletion** (about a week and 30 days respectively).
- **The `gcloud run jobs add-iam-policy-binding` command has no `--condition` flag.** Do not copy service IAM command options onto
  jobs.
- **Cloud Run JSON application logs are parsed into `jsonPayload.message`.** `textPayload` is empty for those entries; only plain
  `print` output, such as the explicit first-admin link, is text payload.
- **The rename tool and extractor must not follow Windows junctions.** The test suite guards against traversal; do not replace the
  explicit junction handling with a naive `os.walk`.
- **The extractor is for File blocks only.** Keep doc 13 and the standard README free of `**File: ...**` blocks so their prose and
  command examples are never materialised into the target.
- **Use the shared `deploy.sh` for both CI and the first deployment.** Its release ordering is migration, API and traffic, worker,
  admin; the migration must succeed before a new API revision is deployed.
- **Cookie Mode B is specified, not implemented.** The bearer-token mode is the baseline. Do not describe the cookie path as
  production-ready without completing its server, client, CSRF, routing and end-to-end tests.

## Maintaining the standard

This folder is the source of truth for the generated starter files. Make changes doc-first:

1. Edit the relevant requirement, explanation and embedded File block in the numbered document.
2. Run the extractor tests and extract to a fresh scratch directory; do not edit the extracted copy as the source of truth.
3. Run the smallest tests covering the changed behavior, then the full validation commands in "Before hand-off" when the change
   crosses components.
4. For `infra/` and workflow changes, repeat the stub-gcloud rehearsal above and check the calls against the real CLI parser.
5. Update cross-references, counts, version statements and this checklist if the evidence or behavior changed.
6. Never use the extractor to copy secrets, `.env`, `.venv`, `node_modules`, `.git`, local data or generated build output.

The validated baseline counts are 138 mid-tier tests, 29 scripts tests (including the rename tests), and 29 extractor tests; the
browser suite has 10 passing local tests and one live-only test that is skipped locally. Counts can change when a focused test is
added or retired; update every reference only after running the suite. The Windows symlink test can skip where symlinks are not
permitted; the junction behavior is tested on Windows.

## Outside the baseline

Multi-region deployment, private networking/VPC, Cloud Armor or a WAF, custom domains, CDN tuning, queues/Pub/Sub, GKE, Terraform,
additional environments, and cookie-mode authentication are not included as implemented features. Require a human decision, update
the architecture and threat model, and add tests and operational evidence before including any of them.
