# GCP application conversion standard

This folder is an instruction set and a tested starter-file source for converting an existing application to a Google Cloud
architecture. It is not a deployable app by itself. A coding agent uses the playbook to port the source app one capability at a
time; a human makes the decisions and performs all cloud setup and deployment.

## Architecture

```text
Browser
  |
  v
Firebase Hosting: React + TypeScript + Bootstrap + SCSS
  |                         |
  | static files             +-- Hosting rewrite (optional Mode B) --+
  |                                                               |
  +---------------------------------------------------------------v
                                                        Cloud Run: FastAPI + Uvicorn
                                                                  |
                                                Cloud SQL Python Connector
                                                                  |
                                                                  v
                                                        Cloud SQL: PostgreSQL
```

The default app API uses bearer tokens. Firebase Hosting serves the frontend; the browser calls the public Cloud Run API, and
FastAPI validates the app's opaque session against PostgreSQL. Cookie-based same-origin routing through a Hosting rewrite is
described in `05-auth-spec.md` as Mode B, but is a specification only, not an implemented baseline feature.

### Two permission planes

- **Application authentication and authorization:** users, password hashes, sessions, roles and permissions are in PostgreSQL.
  FastAPI owns registration, e-mail verification, login/logout, password reset and permission checks. Optional Google sign-in
  verifies a Google ID token and maps it to the same application-user model; it does not replace the app's roles.
- **Google Cloud IAM:** IAM controls who can deploy, operate Cloud Run and connect to Cloud SQL. Deployed services use Cloud SQL
  IAM database authentication through the Cloud SQL Python Connector. Workload Identity Federation (WIF) lets GitHub Actions
  deploy without a long-lived service-account key.

The default login is email/password with opaque, database-backed sessions; passwords use Argon2id and verification/reset links are
single-use. Roles and route permissions are checked server-side. The optional Google login is a second way to establish an
application identity, not a Google IAM role grant.

## Naming

The sample values throughout the numbered documents are `myapp` (slug), `MyApp` (display name), `my-gcp-project` (project id),
and `us-west1` (region). Replace them with values approved for the target. Project ids are globally unique and cannot be changed
after creation.

The reference application and this starter use different directory names:

| Purpose | Reference app | Converted starter |
|---------|---------------|--------------------|
| FastAPI service | `backend/` | `midtier/` |
| Database schema and migrations | `backend-db/` | `backend/` |
| React frontend | `frontend/` | `frontend/` |

Do not infer a tier from a folder name in the reference repository. In this standard, `backend/` is PostgreSQL-related assets, not
the API service.

The user requirement said "Unicorn"; the ASGI server is **Uvicorn** (`uvicorn`).

## Start a conversion

Give the coding agent the following prompt, filling in every bracketed value. The source path is read-only. Work in a separate
target repository or worktree; do not copy source credentials, data or generated dependencies.

```text
Convert the application at [SOURCE_PATH] into [TARGET_PATH] using the instruction set
at [PATH_TO_TARGET]/docs/gcp-standard/README.md.

Target slug: [LOWERCASE_SLUG]
Display name: [DISPLAY_NAME]
GCP project id: [PROJECT_ID]
GitHub repository: [OWNER/REPOSITORY]
GCP region: [REGION]

Read and follow 01-conversion-playbook.md phase by phase. Treat SOURCE_PATH as read-only.
Do not run commands that create or modify GCP resources, change IAM, deploy, or spend money.
Never copy or print secrets, .env files, credentials, database dumps, .venv, node_modules,
or .git. Port one capability at a time and run its tests before moving on.

Complete Phase 0 and Phase 1, write docs/conversion-plan.md, then stop for human approval
before Phase 2. Record open questions and decisions rather than guessing. After approval,
continue through the playbook, run its tests and validation, and deliver the required
docs/conversion-report.md and a concise hand-off summary.
```

Before handing over the source, the human should review the conversion plan and make the decisions D1–D9. The agent must stop at
the playbook's stop-and-ask triggers. The agent prepares infrastructure files and tests them locally; the human performs the
first deployment in the order in `11-iam-and-infra.md`.

### Rename procedure

In Phase 2, the agent runs `scripts/rename_app.py` once on the extracted target, supplying the approved slug, display name and
project id. It then reviews the diff, runs `scripts/test_rename_app.py` and checks for remaining sample names. This is the one-time
materialisation step; do not run it on this standard's `docs/gcp-standard/` directory. Step 3 in the infrastructure runbook is a
human verification that the rename and remaining configuration are complete, not a second rename.

### Extractor

Code skeletons are embedded in the numbered documents in marked File blocks. The extractor writes them to the target tree; the
documentation remains the source of truth. Only copy `docs/gcp-standard/` into a target repository. Never copy the reference
application wholesale.

From the repository root, preview extraction and run its tests:

```bash
python docs/gcp-standard/tools/extract_blocks.py --target ../target-app --dry-run
python -m unittest discover -s docs/gcp-standard/tools -v
```

After review, extract into a fresh target. By default, existing files are an error; `--skip-existing` leaves them unchanged, and
`--force` overwrites them. Use `--force` only when intentionally regenerating files from the documentation:

```bash
python docs/gcp-standard/tools/extract_blocks.py --target ../target-app
```

The extractor checks paths and refuses traversal, including Windows junction escapes. Keep the target outside the standard folder.
Doc 13 and this README deliberately contain no File blocks.

## Instruction files

| File | Purpose |
|------|---------|
| `01-conversion-playbook.md` | Agent workflow, phases 0–9, stop conditions, mapping tables, definition of done and report template |
| `02-frontend.md` | React + TypeScript + Bootstrap/SCSS frontend and Firebase Hosting |
| `03-midtier.md` | Python/FastAPI/Uvicorn service, settings, logging and Cloud Run contract |
| `04-backend-postgres.md` | PostgreSQL schemas, roles, migrations, Cloud SQL and database access |
| `05-auth-spec.md` | Authentication/authorization requirements, threat model, decisions and token transport modes |
| `06-auth-midtier-core.md` | Passwords, sessions, permissions, rate limits and middleware implementation |
| `07-auth-api.md` | Authentication API contracts, e-mail and optional Google sign-in |
| `08-auth-ops-and-example.md` | Admin operations and the example feature/API |
| `09-auth-frontend.md` | Login, registration, account flows, protected routes and API client |
| `10-testing.md` | Unit, integration, browser, authorization and mutation testing |
| `11-iam-and-infra.md` | Resource names, IAM roles, setup scripts, human runbook and operations |
| `12-cicd.md` | GitHub Actions, WIF, release ordering, rollback and pipeline validation |
| `13-checklists-and-pitfalls.md` | Before-handoff commands, local infrastructure rehearsal, first-deploy evidence and lessons |
| `tools/extract_blocks.py` | Safe extraction of embedded starter files |
| `tools/test_extract_blocks.py` | Extractor path-safety and behavior tests |

The auth specification is the invariant: implementation documents and tests must preserve its requirements. The order of files is
intentional; read `01-conversion-playbook.md` first and follow its phase-specific reading list rather than attempting to implement
all tiers at once.

## Human decisions and limits

The playbook records decisions D1–D9 and explains when to stop for a human. Among other things, those decisions cover server-side
rendering, dedicated versus shared Cloud SQL, mail provider, bearer versus cookie transport, organisation policies, database tier,
environments, Google sign-in and budget.

This baseline does not provide multi-region failover, private VPC networking, a custom domain, a WAF, queues, GKE, Terraform or
implemented cookie-mode auth. Cloud Run's filesystem is ephemeral; database capacity, Argon2 memory, request time limits and SMTP
delivery must be considered for the target workload. See the relevant requirements and pitfalls before accepting the baseline
defaults.

## Licensing and source handling

Check the source application's licence and dependency licences before porting code. If there is no licence, do not assume that the
code is available for reuse; ask the project owner or legal contact. The standard describes an architecture and includes its own
starter snippets, but that does not grant rights to the source application's code or data.

Keep the source repository unchanged. Do not copy `.env`, secrets, credentials, database dumps, `.venv`, `node_modules`, `.git`,
build output or local user data. Report findings by path and rule; never include secret values. If an exposed credential is found,
tell the owner to rotate it and address repository history through the owner's approved process.
