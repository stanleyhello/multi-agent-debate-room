# 01 — Conversion playbook

The procedure a coding agent follows to turn an existing application (**the source**) into an application that meets this
standard (**the target**): React, TypeScript and Bootstrap/SCSS on Firebase Hosting; Python, FastAPI and Uvicorn on Cloud Run;
PostgreSQL on Cloud SQL; e-mail-and-password accounts stored in that database; the platform governed by Google IAM.

This document says **what to do and in what order**. Documents 02 to 12 say what the result must look like and contain the
baseline code; document 13 holds the checklists. Read `README.md` first.

The agent's work ends at **a branch that is ready to push with every test green** (phases 0 to 8). Whatever creates cloud
resources, spends money or needs a person's credentials is done by a human afterwards (phase 9 and `11-iam-and-infra.md`).

## Requirements

| ID | Rule |
|----|------|
| CV-1 | **The source is read-only.** Never edit, move or delete anything in it. Read it, then write the ported logic into the target. Never copy `.env*` files, key or credential files, `.venv`, `node_modules`, `.git`, build output, caches or logs, and do not paste framework code you have not understood. |
| CV-2 | **Never print, log, commit or paste a secret.** A scan that finds one reports the path and the rule that matched, never the value. A secret found in the source is a finding for the human: it must be rotated, whatever happens to the conversion. |
| CV-3 | **One capability at a time, tests after each.** A capability is a vertical slice: table, route, page and tests. Finish and commit it before starting the next one; the whole suite stays green at every commit. No big-bang rewrite. |
| CV-4 | **The standard wins.** Where the source and the standard disagree, follow the standard. A deviation needs a **variance**: an entry in `docs/conversion-plan.md` that names the requirement ID, the reason and the human who approved it. Never weaken a requirement, a limit or a test silently, and never edit a test to make it pass. |
| CV-5 | **Never change a cloud resource and never use the human's credentials.** No `gcloud` command that creates, updates, deletes or binds anything; no `gh secret` or `gh variable`; no `firebase deploy`; no connection to a real database; none of the `infra/NN-*.sh` scripts and no `deploy.sh release`. Local checks, `--help`, `bash -n`, `shellcheck` and `deploy.sh validate` are fine. The agent prepares, the human executes (`11-iam-and-infra.md`, "Human-only steps"). |
| CV-6 | **Do not guess what you cannot see.** When the source's behaviour is unclear (who may see what, rounding, time zones, retries), ask, or record an open question in the plan. A guess inside authorization or money-handling code is a defect. |
| CV-7 | **Edit the baseline in place and keep its shape.** After extraction the baseline *is* the application: change files where they are, keep the module names and the test layout so the documents still describe the code, and never re-extract over edited files. Do not edit documents 01 to 13 inside the target; improvements go back to the standard's owner (phase 9). |
| CV-8 | **Security code changes only through a variance.** `app/auth/*`, `002_auth.sql`, the privilege tests and `.github/workflows/deploy.yml` change only for a recorded reason, with their tests in the same commit, and the mutation tables in `10-testing.md` are re-run afterwards. |
| CV-9 | **A skipped test is not a passing test.** The database tests are skipped unless `TEST_ADMIN_DSN` is set. Report passed, failed and skipped separately, remove the cause of every skip, and never write "all green" while anything was skipped. |
| CV-10 | **Ask rather than assume** when a trigger in "Stop-and-ask triggers" fires. Say what you propose, what it costs and what you will do if nobody answers. |
| CV-11 | **Respect licences.** Ask who owns the source and on what terms it may be reused before porting code from it. The documents in `docs/gcp-standard/` carry no licence file; the repository owner chooses one before they are shared outside the team. |
| CV-12 | **Report what is true.** The final report (end of this document) lists what ran, what passed, what was skipped, what could not be verified without GCP, every variance, every open question and every human step still open. |

## The decisions

Nine decisions belong to the human. For each one the agent proposes the default below, states its consequence in one sentence
and waits. If nobody can answer, it records the default in the plan as *assumed* (D3, which has no default, as *open*) and
continues with the work that does not depend on it. D1 is defined here; the others live where the table points.

| ID | Decision | Default to propose | Defined in |
|----|----------|--------------------|------------|
| D1 | The source renders its pages on the server | Rebuild as a client-rendered single-page app | below |
| D2 | Dedicated or shared Cloud SQL instance | Dedicated `<app>-db` | `11-iam-and-infra.md` |
| D3 | E-mail provider and sending domain | none: a required choice (STARTTLS on port 587 or 2525) | `11-iam-and-infra.md` |
| D4 | Where the browser keeps the session token | `Authorization: Bearer` header | `05-auth-spec.md`, 8.1 |
| D5 | An organisation policy blocks public access to the API | decided only if script 50 stops | `11-iam-and-infra.md` |
| D6 | Cloud SQL version, edition and tier | PostgreSQL 18, Enterprise, `db-g1-small` (no SLA) | `11-iam-and-infra.md` |
| D7 | Number of environments | One | `11-iam-and-infra.md` |
| D8 | "Sign in with Google" | Off | `11-iam-and-infra.md` (details: `05-auth-spec.md`, 8.4) |
| D9 | Monthly budget and alerts | 50 USD, alerts at 25, 40 and 50 | `11-iam-and-infra.md` |

### D1 — The source renders HTML on the server

This applies to server templates (Django, Flask with Jinja, Rails, PHP, Razor, JSP), to server-rendered Next.js or Nuxt, and to
anything that needs a server to produce the first HTML. Firebase Hosting serves static files, so the target renders in the
browser.

* **Default:** rebuild every page as a React route that calls the JSON API; the server only returns data. Each template becomes a
  component and each form a controlled form that posts to an endpoint.
* **Consequence:** the first paint waits for the JavaScript bundle and for the API. That is acceptable for applications behind a
  sign-in and for internal tools. It is the wrong trade for a public content site that lives on search traffic.
* **Alternatives**, each needing a variance and a design from the agent: prerender the public pages at build time (static
  generation is not part of the baseline), or serve HTML from Cloud Run (a different architecture that this standard does not
  define; server-rendered Next.js on Cloud Run is an example).
* Stop and ask if the source depends on server rendering for search ranking, link previews or use without scripts.

## Phase 0 — Orient

**Goal.** Know what you convert, where, with which tools, and whether the source is safe to read, before the target exists.

**Read.** `README.md`; `11-iam-and-infra.md`, "Human-only steps".

**Do.**

1. Ask the human for the inputs below in one message and propose a value for each. Everything except the project id has a sensible
   default. Do not start phase 2 without the project id: it is written into the database bootstrap, the IAM user names and the tests.

   | Input | Rule | Example |
   |-------|------|---------|
   | Source path | read-only | `C:\src\billing-old` |
   | Target repository | a new, empty repository (preferred), or a new branch of the source repository (then moving the old files out of the way is part of the port) | `C:\src\billing` |
   | Slug | 3-16 lowercase letters or digits, starting with a letter; it becomes the service, database, role, secret and image names | `billing` |
   | Display name | 2-40 characters: letters, digits, spaces, `.` and `-`; shown in the page title, the header and e-mails | `Billing Portal` |
   | GCP project id | 6-30 lowercase letters, digits and hyphens; the project itself may be created later | `acme-billing` |
   | GitHub `OWNER/REPO` | where CI runs | `acme/billing` |
   | Region | default `us-west1` | `us-west1` |
   | Decision maker | who answers D1 to D9 and runs the human-only steps | a name |

2. Check the tools and report their versions: Python 3.12, Node 22 or newer with npm, git, and Docker for the local PostgreSQL (or
   an existing PostgreSQL 18 on `127.0.0.1` and its `TEST_ADMIN_DSN`). `shellcheck` and `actionlint` are wanted but optional. On
   Windows run the `infra/*.sh` scripts in Git Bash or WSL; the Python and Node commands run in any shell (`10-testing.md`,
   "Running the suite", has the PowerShell forms). Report a missing tool; never work around it (for example, never test against
   SQLite instead of PostgreSQL).
3. Create the target (or the branch) and copy **only** the folder `docs/gcp-standard/` into it, at the same path. Commit it as
   "Add the GCP standard". Nothing else from wherever the standard came from goes in.
4. Scan the source for secrets. `-l` prints file names and never the matching text; keep it, and report paths and rule names only:

   ```bash
   cd SOURCE_PATH
   git ls-files | grep -Ei '(^|/)(\.env[^/]*|id_rsa[^/]*|[^/]*\.(pem|key|p12|pfx|tfstate)|[^/]*(credential|secret|service.?account)[^/]*\.json)$' | grep -Evi '\.(example|sample|template)$'
   git grep -lIE -e 'BEGIN [A-Z ]*PRIVATE KEY' -e 'AKIA[0-9A-Z]{16}' -e 'AIza[0-9A-Za-z_-]{35}' -e 'gh[pousr]_[0-9A-Za-z]{30,}' -e 'xox[abprs]-[0-9A-Za-z-]{10,}' -e '[a-z]+://[^/[:space:]:@]+:[^/[:space:]@]+@'
   git grep -lIiE -e "(password|passwd|secret|api[_-]?key|token)[\"']?[[:space:]]*[:=][[:space:]]*[\"'][^\"'[:space:]$]{6,}[\"']"
   git grep -lIE -e '^[[:space:]]*[A-Za-z0-9+/=_.!@#%^&*-]{16,}[[:space:]]*$' -- '*.txt' '*.md' '*.csv' '*.ini' '*.cfg' '*.conf' '*.properties'
   git ls-files | grep -Ei '\.(pptx?|docx?|xlsx?|pdf)$'
   ```

   A hit is a lead, not proof: test fixtures match the third search, and package manifests such as `requirements.txt` match the
   fourth, which looks for the classic pasted password, a long token alone on a line of a notes file. If the source is not a git
   repository, replace `git grep -lIE` by `grep -rlIE --exclude-dir=node_modules --exclude-dir=.venv`. The last command lists
   slide decks and office files, which these searches cannot read and which are a classic hiding place for pasted credentials:
   ask the human to look at them. Copy no matched file before the human has looked at it.
5. Ask who owns the source and on what terms it may be reused (CV-11).
6. Note the source's state, so that the report can show it was left unchanged (CV-1): `git -C SOURCE_PATH rev-parse HEAD` and
   `git -C SOURCE_PATH status --short` (skip this when the source is not a git repository).

**Done when.** The inputs are confirmed in writing, the tool versions and the scan result are reported, and the standard
documents are committed in the target.

**Stop and ask.** There is no project id; the scan found credentials (report them, recommend rotating them and ask whether to
continue); the source's licence does not allow reuse.

## Phase 1 — Inventory and plan

**Goal.** A written plan the human approves, so that nothing downstream rests on a guess.

**Read.** `05-auth-spec.md`, 6 and 10 (what the standard does not cover); "Stop-and-ask triggers" below.

**Do.**

1. Inventory the source by reading it. Do not run it against real data and do not start it with its production configuration.
   Collect:

   | Area | Collect |
   |------|---------|
   | Stack | languages, frameworks, package manifests, build and test tools, Dockerfiles, CI files, current hosting |
   | Capabilities | every user-visible feature; every endpoint (method, path, who may call it, request, response, errors); every scheduled or background task; every external integration |
   | Data | tables or collections with columns and types, row counts, sensitive or personal columns, files and blobs, what is derived and what is the source of truth |
   | Identity | how people sign in today, number of accounts, password hash algorithm, roles, permissions and flags, SSO, API keys, any sharing or tenant model |
   | Configuration | environment variable and secret **names** (never values), feature flags |
   | Limits | longest request, streaming, WebSockets, upload sizes, rate limits, expected traffic and data volume, availability and residency requirements |
   | Tests | what exists, how it runs, which behaviours it pins |

2. Write `docs/conversion-plan.md` from the template below. Every capability gets a row; every variance cites a requirement ID.
3. Choose the **port order**: first a thin vertical slice that touches every tier (one table, one route, one page, with their
   tests), because it proves the pipeline early; then the rest by dependency; capabilities that handle money, permissions or
   deletion once the pattern is proven; irreversible or bulk data operations last.
4. **Stop and wait for the human to approve the plan.** If nobody can answer, mark the status "defaults assumed" and continue only
   with work that does not depend on an open item.

The template (create the file with these headings and fill every table; delete no heading):

````markdown
# Conversion plan: <source name> to <display name>

Status: draft | approved by <name> on <date> | defaults assumed (nobody was available)

## 1. Inputs
(the table from phase 0, filled in)

## 2. Capabilities
| # | Capability | Source location | Tables | Endpoints | Pages | Jobs | Who may use it | Port order |
|---|------------|-----------------|--------|-----------|-------|------|----------------|------------|

## 3. Data
Tables and sizes, sensitive columns, files and blobs, type-map decisions, how existing data will be imported (phase 3).

## 4. Identity
How people sign in today and how many accounts exist. Source roles and flags mapped to roles and permissions:

| Source role or flag | Standard role | Permissions |
|---------------------|---------------|-------------|

Sharing or tenant model: none | describe (outside the baseline, see 05-auth-spec.md, 6).

## 5. Background work and integrations
| Name | What it does | Trigger | Home in the standard (inline in a route, Cloud Run Job with Cloud Scheduler, outside the baseline) |
|------|--------------|---------|---------------------------------------------------------------------------------------------------|

## 6. Configuration and secrets (names only)
| Name | Public setting (infra/prod.env) or secret (Secret Manager) | Who supplies the value |
|------|------------------------------------------------------------|------------------------|

## 7. Limits
Longest request, streaming, uploads, expected traffic, availability, residency.

## 8. Decisions
| ID | Proposal | Consequence in one sentence | Decision | Decided by and date |
|----|----------|-----------------------------|----------|---------------------|
| D1 | | | | |
(D2 to D9 in the same form)

## 9. Variances
| # | Requirement ID | What the source needs | Proposed deviation | Approved by |
|---|----------------|-----------------------|--------------------|-------------|

## 10. Risks and open questions

## 11. Port order and test strategy
````

**Done when.** The plan is approved, or marked "defaults assumed" with the open items listed.

**Stop and ask.** Any trigger in "Stop-and-ask triggers"; a capability whose behaviour you cannot determine from the source.

## Phase 2 — Materialise the baseline

**Goal.** The target holds the complete baseline under the application's own names, and the baseline's tests pass **before a
single line of the source is ported**. A failure later is then yours; a failure now is the environment's.

**Read.** `README.md`, "Rename procedure" and "Naming"; `10-testing.md`, "Running the suite" and "Browser tests".

**Do.**

1. **Extract the files.** The documents contain every baseline file as a block headed `` **File: `path`** ``. The extractor writes
   them with LF line endings and, by default, refuses to overwrite anything (it lists the files in the way and writes nothing):

   ```bash
   python docs/gcp-standard/tools/extract_blocks.py --target . --dry-run
   python docs/gcp-standard/tools/extract_blocks.py --target .
   ```

   If it stops because a file already exists (for example a `.gitignore` the hosting service created), run it again with
   `--skip-existing` and merge the skipped files by hand from their blocks. Never use `--force` in a tree that holds edits (CV-7).
   Only blocks with a `File:` header are extracted; the plan and README templates in this document are not.
2. **Rename the sample.** The baseline is written for a sample application: slug `myapp`, display name `MyApp`, project id
   `my-gcp-project`. The tool replaces exactly those three tokens everywhere outside `docs/gcp-standard/`:

   ```bash
   python scripts/rename_app.py --slug billing --name "Billing Portal" --project acme-billing --dry-run
   python scripts/rename_app.py --slug billing --name "Billing Portal" --project acme-billing
   git add -A
   git grep -n -I -e myapp -e MyApp -e my-gcp-project -- . ':!docs/gcp-standard' ':!scripts/rename_app.py' ':!scripts/test_rename_app.py'
   ```

   The tool exits 1 and lists the files it will not rewrite blindly ("NOT RENAMED": not UTF-8; "NOT SCANNED": larger than 1 MB);
   edit those by hand. It skips binary files silently. The last command must print nothing (`git grep` then exits 1): a line it
   prints is a leftover, except a value of your own that merely contains a sample word, such as a project id `myapp-prod`.
3. **Fill in what the tool cannot know.** In `infra/config.sh` set `GITHUB_REPO=OWNER/REPO` and the sizes the plan chose (D6). In
   `infra/prod.env` check `APP_BASE_URL` and `CORS_ORIGINS` (the rename already made them `https://<project>.web.app` and
   `.firebaseapp.com`; a custom domain changes both), the domain in `EMAIL_FROM`, `SMTP_HOST` and `SMTP_USER` (D3). A value that is
   still unknown stays as the placeholder and goes into the plan's open questions. `deploy.sh validate` only *warns* about
   `example.com`.
4. **Run the baseline** the way `10-testing.md` describes (it also gives the PowerShell forms): start PostgreSQL
   (`docker compose -f backend/docker-compose.yml up -d`), create the virtual environment in `midtier/`, install
   `requirements-dev.txt`, set `TEST_ADMIN_DSN`, then

   ```bash
   cd midtier && ruff check . && ruff check --config ruff.toml ../scripts && python -m unittest discover -s tests -t . -v
   cd ../frontend && npm install && npx playwright install chromium && npm test    # npm install creates package-lock.json
   cd .. && python3 -m unittest discover -s scripts -v && bash infra/deploy.sh validate
   shellcheck infra/*.sh        # optional, but CI runs it
   ```

   Run the browser suite from a shell where `python` resolves to the interpreter that has `requirements-dev.txt` installed, or
   set `E2E_PYTHON`. Commit `frontend/package-lock.json`: CI uses `npm ci`.
5. **Record the result** in the plan: counts of passed, failed and **skipped** tests per suite, the tool versions and anything
   that needed a workaround. A clean baseline has 0 skipped Python tests (CV-9) and exactly one skipped browser test, "Firebase
   Hosting sends the security headers", which only runs against the deployed site. Commit it as "Baseline".

**Done when.** The renamed baseline passes everything above, the leftover-name search is empty and the baseline is committed.

**Stop and ask.** The rename tool reports a file it could not rewrite and you cannot tell how to edit it; a baseline test fails.
Do not edit the test: find out whether the environment is at fault (Docker not running, port 5432, 4173 or 8080 taken, an old
PostgreSQL) and fix that; if the standard itself is wrong, report it as a defect in the standard (phase 9) and stop.

## Phase 3 — Data model and permissions

**Goal.** The source's data is described by migrations, and every access rule of the source is a permission granted to a role.

**Read.** `04-backend-postgres.md` (DB-1 to DB-11, the migration runner); `05-auth-spec.md`, 6 (the authorization model);
`08-auth-ops-and-example.md` (migration 003 and "Adding a feature").

**Do.**

1. **Take the source schema as the specification:** ORM models, DDL, the migration history. For a document store, use the code that
   reads and writes it and sample documents the human supplies. Never connect to the source's production store. Decide for each
   table whether to keep, merge or drop it, or whether it leaves the database: files and blobs do not go into PostgreSQL, so ask (a
   stop-and-ask trigger).
2. **Design the tables** in the schema `app` (never `public`, never `auth`) with the data-type map below. A row a user owns gets
   `owner_id uuid NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE` and an index that starts with `owner_id` (AU-16). Add
   `CHECK` limits that match the API limits, named constraints and indexes, and the `set_updated_at` trigger where the table has
   `updated_at`.
3. **One migration per capability:** `backend/migrations/004_<capability>.sql`, `005_…` (gaps are allowed, duplicates are not). Insert
   the capability's permissions and their `auth.role_permissions` rows **in the same file**. No `BEGIN` or `COMMIT`; a statement that
   cannot run in a transaction goes alone in a `NNN_<name>.notx.sql` file (DB-6). Before the first deploy there is no running
   revision, so the first release is free; after it every migration obeys expand/contract (DB-7).
4. **Translate access rules into roles and permissions** (the procedure is in "Authorization mapping" below). Roles do not
   inherit, and a new permission reaches a role only when a migration grants it.
5. **Run the whole suite after each migration.** A broken migration fails every database test at once. When a capability relies on a
   grant, constraint or trigger, add a database test that runs as the application role (`PrivilegeTests` in `10-testing.md`).
6. **Plan the data import** (as a note in the plan, to be built in phase 6): existing rows reach the new tables through a one-off
   tool that reads an export file the human supplies and writes to a database it is *told* to use. The tool lives in
   `midtier/tools/` with its tests in `midtier/tests/`: that folder is not copied into the image (the Dockerfile copies
   `midtier/app` only), and the mid-tier suite already has PostgreSQL and the dependencies. Do not put it in `scripts/`: the
   scripts' tests run with the bare interpreter before any package is installed.

**Done when.** Every kept table has a migration, the permissions exist, the suite is green with 0 skipped tests, and the plan's data
section lists what was dropped and why.

**Stop and ask.** Files or blobs; a sharing, team or tenant model; data that is not relational (a graph, time series, search index);
personal or regulated data the plan did not mention; a data volume that does not fit the tier chosen in D6.

## Phase 4 — Port the mid-tier, one capability at a time

**Goal.** Every capability of the source works as a FastAPI router over PostgreSQL, behind the standard's authorization, with tests.

**Read.** `03-midtier.md` (MT-1 to MT-16); `08-auth-ops-and-example.md`, "Adding a feature"; `10-testing.md`, "Testing a new feature";
`05-auth-spec.md`, 6.

**Do, for each capability in the plan's port order** (CV-3):

1. Read the whole capability in the source (route, validation, queries, side effects, error cases, tests) and write down its observable
   contract: inputs and limits, outputs, status codes, who may call it, what it changes, what it calls. Unclear parts become open
   questions (CV-6).
2. Make sure its migration and permissions exist (phase 3).
3. Write the router `midtier/app/api/<capability>.py` modelled on `notes.py`:
   * `router = APIRouter(prefix="/<resource>", tags=["<resource>"])`; one `Annotated[CurrentUser, Depends(require_permission("<resource>.<action>"))]`
     alias per access level; the guard is the permission, never a role name;
   * failures raise `AppError(status, code, message)` (`app/errors.py`), which the envelope turns into `{"error": {"code", "message"}}`;
   * bound parameters only (`$1`), an `owner_id = $n` condition on every query of owned data, ids bounded to the `bigint` range, lists
     keyset-paginated with a capped `limit`, Pydantic models with explicit length limits (MT-13);
   * include the router in `create_app` (`app/main.py`: import the module and call `app.include_router(<module>.router)`).
4. Apply the porting rules below.
5. Write the tests at the lowest layer that proves each behaviour (TS-1), and the three authorization tests of TS-5. Port the source's
   test **cases** (inputs and expected outputs), not its test code, which targets another framework. Keep `unittest`.
6. Run `ruff check .` and the whole suite. Both must be green before the commit.
7. Prove that the new guard can fail (`10-testing.md`, "Testing a new feature", step 8): delete the `require_permission` or the
   `owner_id` condition, watch the test fail, restore it.
8. Commit as "Port <capability>".

**Porting rules**

| The source does this | The target does this |
|----------------------|----------------------|
| A blocking call (`requests`, a sync SDK, CPU-heavy work) inside an async route | Run it with `asyncio.to_thread(...)` under `asyncio.wait_for(..., timeout)` and never inside `db.acquire()` (MT-6) |
| `BackgroundTasks`, threads, fire-and-forget tasks, in-process schedulers | Do the work inline with a timeout, or make it a Cloud Run Job triggered by Cloud Scheduler (MT-11) |
| Module-level caches, counters, sessions or files that matter for correctness | Keep the state in PostgreSQL, or ask when it is a file (MT-4); Cloud Run's filesystem is ephemeral |
| Settings read from files, constants or scattered `os.environ` calls | Add a field to `Settings` (`app/settings.py`), a line in `infra/prod.env` or a Secret Manager secret (MT-3, IN-6) |
| Ad-hoc error bodies, HTML error pages, stack traces to the client | `AppError` and the envelope (MT-7) |
| `print`, request-body logging, logging a token or an address | The JSON logger, nothing secret or personal (MT-8) |
| Unbounded input (a list parameter, free text, a page size) | Pydantic limits, a capped `limit`, keyset pagination |
| Long responses or streams | A generator that acquires a connection per query (MT-6), a raised timeout on that route only, called on the `run.app` URL (Firebase Hosting cuts off at 60 s) |
| Third-party API keys used from the browser | Calls from the API with the key in Secret Manager; the browser never holds it (FE-5) |
| `pytest`, fixtures, a mocked database | `unittest`, the real PostgreSQL harness (`10-testing.md`, TS-2) |
| Its own login, session or token code | Delete it; the standard's authentication replaces it (phase 6) |

**Retiring the notes example.** `notes` is the worked example, and it is wired into more than the files that carry its name. Copy its
pattern to the first real capability, point the tests at it, and only then delete the example, **before the first deploy** (after a
deploy you add a migration that drops the table and never edit the applied `003`). The places to change:

* `backend/migrations/003_example_notes.sql`, `midtier/app/api/notes.py`, and the import and `include_router` lines in `app/main.py`;
* `test_database.py` (the migration-list assertion; the `app.notes` privilege test), `test_auth_api.py` (the expected `permissions`
  list of `GET /auth/me`), `test_authorization.py` (the `reader` role built from `notes.read`, and `OwnerScopedDataTests`);
* `frontend/src/pages/Notes.tsx`, its route in `App.tsx`, its link in `Layout.tsx`, and the notes journey in `frontend/e2e/auth.spec.ts`;
* mutation 3 in the table of `10-testing.md`, which then targets your own router.

Search the whole tree with `git grep -n -i notes` until only your intended mentions remain, and reset your local database
(the checksum of an applied migration is verified, so editing 003 in place breaks a database that already ran it).

**Done when.** Every capability in the plan is ported, or deferred in the plan with the human's agreement; the source's code is not
imported or called at runtime; ruff is clean and the suite is green with 0 skipped tests.

**Stop and ask.** A capability that needs something the porting rules do not cover; an endpoint whose access rule the source does not
make clear; any trigger in "Stop-and-ask triggers"; the urge to disable a test or lower a limit.

## Phase 5 — Port the frontend

**Goal.** Every user-visible capability exists as a strict-TypeScript React page that talks to the API through the one API module,
and one Playwright journey proves it.

**Read.** `02-frontend.md` (FE-1 to FE-10, and its table "What to do with the source application's UI"); `09-auth-frontend.md`.

**Do.** Convert a page only after the API behind it exists (phase 4), in the plan's port order.

1. **Routes.** Add each page to `frontend/src/App.tsx` inside `<RequireAuth>`, wrapped in the `<RequirePermission permission="…">`
   that matches the permission its endpoints require, and add a navigation link shown only when `can('…')` is true
   (`components/Layout.tsx`). Hiding a link is a convenience; the API is the enforcement (FE-7).
2. **Components.** Convert `.js` and `.jsx` to `.tsx` one file at a time with typed props and typed API payloads (`interface`, never
   `any`). Replace the source's UI kit with `react-bootstrap` components and Bootstrap utility classes, and its custom styles with
   SCSS variables in `src/styles/main.scss`. Port behaviour and layout, not pixel values. No CSS-in-JS, no second UI kit (FE-1, FE-4).
3. **API calls.** One typed function per endpoint, all of them built on `api()` from `src/api/client.ts`. Nothing else calls `fetch`
   and nothing else builds an `Authorization` header (FE-3). Streaming responses need `fetch` with a `ReadableStream`, which belongs
   in that module too: `EventSource` cannot send an `Authorization` header.
4. **Remove the source's own login screens, route guards and token handling.** The standard's pages (`Login`, `Register`, …) replace
   them; do not keep both.
5. **Branding.** Set the name in `Layout.tsx` (the brand), `index.html` (the title) and the `Home.tsx` heading, which also holds
   the sign-in and create-account links for visitors. `e2e/smoke.spec.ts` checks that heading and the "Create account" link by their
   text: change the page and the spec in the same commit.
6. **Accessibility** (FE-8): every input has a visible `Form.Label` bound with `controlId`, spinners have `role="status"`, errors
   render in an `Alert`. Handle the loading, empty and error state of every page.
7. **Configuration.** Build-time values only as `VITE_*` variables, declared in `frontend/.env.example`. The bundle is public:
   no key, no secret, no private URL (FE-5).
8. **Tests.** One journey per user-visible capability in `frontend/e2e/` (TS-7), written like the existing ones: select by what a
   person sees (role, label, text), arrange the people and data through the API (`createPerson`), and assert on the server as well as
   on the page. Do not repeat in the browser what an HTTP test already proves.
9. **Check.** `npm run build` (type-check, then build) and `npm test` pass; then

   ```bash
   git grep -n -E ':\s*any\b|\bas any\b|@ts-(ignore|expect-error)' -- frontend/src frontend/e2e
   ```

   Every hit is removed or carries a one-line reason (FE-2). Open each page in the dev server once and compare it with the source:
   the same information, the same actions and the same states.

**Done when.** Build and browser suite are green (one skipped test, the live-site headers check); the search finds nothing
unexplained; the source's login code is gone from the frontend.

**Stop and ask.** The source uses a component library with no react-bootstrap equivalent (rich-text editor, charts, maps, data
grid, drag-and-drop): propose a small maintained library and record it as a variance only if it brings its own styling system
(FE-1). The source depends on server rendering (D1). It needs WebSockets in the browser.

## Phase 6 — Identity cutover

**Goal.** People sign in with the standard's accounts, the source's login no longer exists, and the people who used the source can
get back in.

**Read.** `05-auth-spec.md` in full (flows in 5, decisions in 8, "not included" in 10, the review checklist in 11);
`08-auth-ops-and-example.md` (`create-admin`).

**Do.**

1. **Delete the source's authentication:** its login and logout endpoints, session or token code, password hashing, user table access,
   login pages and guards, shared PINs and `localStorage` flags. Search for its library and module names until nothing is left
   (05, 11).
2. **Roles and permissions.** Apply the plan's mapping table through a migration that inserts the roles and the `role_permissions`
   rows (see "Authorization mapping"). Check that `GET /auth/me` returns the permissions you expect for each role.
3. **Apply the decisions.** D4: Bearer is implemented; same-origin cookie mode is specified (`05-auth-spec.md`, 8.2) but **not**
   implemented, so choosing it is a variance and a project of its own. D8: leave "Sign in with Google" off unless the human has
   created the OAuth client; then set `GOOGLE_OAUTH_CLIENT_ID` in `infra/prod.env` (CI builds it into the frontend as
   `VITE_GOOGLE_CLIENT_ID`).
4. **E-mail wording.** `APP_NAME` in `app/auth/email.py` was set by the rename; adjust the message texts only if the product needs
   it (the tests pin the links, not the prose). The sender domain belongs to D3.
5. **Existing accounts (only if the source has people to keep).** Write `midtier/tools/import_accounts.py` with its tests in
   `midtier/tests/test_import_accounts.py` (add `midtier/tools/__init__.py`). Requirements:
   * the input is a file the human supplies: e-mail address, display name, whether the source had verified the address, and role names;
   * each address goes through `normalize_email` (`app/auth/email.py`); invalid and duplicate rows are counted, not imported;
   * accounts are created with `repo.create_user(conn, email, None, display_name, verified)` and `repo.grant_role` (`app/auth/repo.py`):
     **no password hash is imported**, ever (the standard verifies Argon2id only), and `verified` is true only where the source really
     verified the address. People set a password with "Forgot password", which also confirms the address (`05-auth-spec.md`, 5.3);
   * role names map through the plan's table, and an unknown role aborts the run instead of being dropped;
   * the default is a **dry run** that prints counts only; writing needs `--apply`; the tool must be told the database it expects
     (`--database NAME`) and refuses when `current_database()` differs, as the migration runner does (DB-8); re-running is harmless
     (`ON CONFLICT (email) DO NOTHING` is already what `create_user` does);
   * it never prints an address, a token or the file's content (MT-8), and it takes its connection string from an argument or its own
     environment variable, never from `Settings`.

   Write and test it against the local database. **Never run it against a real database** (CV-5): the human rehearses it on a clone
   in phase 9. The invitation e-mails are not sent through the public `forgot-password` endpoint (it is rate-limited and
   enumeration-neutral by design): the human sends one message through the mail provider that links to the app's "Forgot password"
   page.
6. **The first administrator** is created by the human with the `<app>-admin` job (runbook row 10), never by an SQL insert, and no
   default password exists.

**Done when.** The source's login code is gone, the roles map to permissions, the import tool (if needed) is tested, the suite is
green with 0 skipped tests.

**Stop and ask.** The source uses single sign-on, LDAP, SAML, multi-factor authentication or API keys (05, 10 lists them as not
included); the people must keep their passwords (the answer is almost always "they reset them"); there are service accounts or
machine clients; accounts belong to organisations or teams (05, 6).

## Phase 7 — Infrastructure and CI: prepare only

**Goal.** The deployment files describe this application. Nothing has been created in the cloud.

**Read.** `11-iam-and-infra.md` (IN-1 to IN-12, "Human-only steps", "Runbook"); `12-cicd.md`, "Adapting the pipeline" and "Validating
changes to the pipeline".

**Do.**

1. **Settings.** Every new setting the code reads is a field of `Settings`; a plain value goes into `infra/prod.env` (a deploy
   replaces the service's plain variables with exactly that file, so a removed line disappears from Cloud Run); a **secret** never
   goes into `prod.env`, `config.sh`, the repository, the image or a GitHub secret. A secret gets a new numbered script modelled on
   `60-smtp-secret.sh` (Secret Manager, `secretAccessor` granted per secret to the service accounts that need it, referenced by
   version), and the human runs it.
2. **Background work.** A maintenance or batch task is a new entry in `TASKS` (`app/jobs/worker.py`); one execution of the worker job
   runs one task, and `12-cicd.md`, "Schema changes without downtime", shows how to start a task on demand. The baseline schedules
   only the nightly purge. A task that needs its own schedule, identity or resources is a new job, and the three jobs
   (`migrate`, `worker`, `admin`) are named in `deploy_job` and `release` (`deploy.sh`), in script 50, in the deployer's grants and
   in the permission preflight with its tests. Propose that design to the human before building it (a stop-and-ask trigger).
3. **Connection budget.** If the plan changed `API_MAX_INSTANCES`, `DB_POOL_MAX` or the tier, redo the arithmetic of DB-11:
   `max-instances × DB_POOL_MAX ≤ 0.8 × max_connections`.
4. **`.github/CODEOWNERS`.** Ask the human for the GitHub user or team that must review changes to the pipeline and create

   ```text
   /.github/ @OWNER_OR_TEAM
   /infra/ @OWNER_OR_TEAM
   ```

   Branch protection that enforces it is a human step (`11-iam-and-infra.md`, "Human-only steps", 9).
5. **Validate locally** (`12-cicd.md`, "Validating changes to the pipeline"): `actionlint` (with `shellcheck` on the `PATH`),
   `shellcheck infra/*.sh`, `bash -n infra/*.sh`, `bash infra/deploy.sh validate`, `python3 -m unittest discover -s scripts -v`,
   `ruff check --config midtier/ruff.toml scripts`. **Never run scripts 10 to 60, `deploy.sh release` or the deploy job** (CV-5).
6. **Leave the workflow's security properties alone** (CV-8): SHA-pinned actions, no `pull_request_target`, no credentials on pull
   requests, the permission preflight. A change there needs a variance and the policy test updated in the same pull request.

**Done when.** The checks in step 5 pass, `config.sh` and `prod.env` match the plan (placeholders recorded as open questions) and
the list of secrets the human must create is in the plan.

**Stop and ask.** A GCP service the baseline does not use (Pub/Sub, Cloud Tasks, Cloud Storage, BigQuery, Memorystore, Vertex AI);
a second environment (D7); a custom domain; anything that needs a credential.

## Phase 8 — Hardening, documentation and proof

**Goal.** Evidence, not belief, that the converted application is safe to hand over.

**Do.**

1. **Prove the new tests can fail.** Re-run the mutation tables of `10-testing.md` ("Prove the suite can fail") after any change to
   the guard, session, token or Google code; for each new route family do the same with its own guard and `owner_id` condition.
   Restore every file afterwards (`git checkout -- <file>`), then confirm `git status` is clean.
2. **Review against `05-auth-spec.md`, 11** (the conversion checklist). Write one line per bullet into the final report: done, or
   what is open.
3. **Write the application's `README.md`** from the template below, with the commands you actually ran in phase 2.
4. **Retire the notes example** if that has not happened (phase 4).
5. **Prove it in a fresh clone.** Clone the target into an empty folder, follow its README from the first line, and run every suite
   there. A pass in the working copy proves nothing about files that are ignored, untracked or only on your machine.
6. **Scan the target** with the phase 0 commands. Report paths and rules only.
7. **Update the plan** (status, variances, open questions) and write the final report.

The README template (a fenced block, not a file to extract):

````markdown
# <Display name>

<One sentence: what the application does and for whom.>

React + TypeScript + Bootstrap on Firebase Hosting, FastAPI on Cloud Run, PostgreSQL on Cloud SQL. The architecture and the rules it
follows are in `docs/gcp-standard/README.md`.

## Features
| Feature | Permission | Page | API |
|---------|------------|------|-----|

## Run it locally
(the exact commands from phase 2, for the platforms the team uses)

## Test it
(commands, and the expected counts: passed, skipped)

## Deploy
Once, by a person: the runbook in `docs/gcp-standard/11-iam-and-infra.md`. Afterwards a merge to `main` deploys.

## Configuration
Public settings: `infra/prod.env`. Secrets (names only): <list>. Code: `midtier/app/settings.py`.

## Operate it
Roll back, rotate a secret, restore a backup: `docs/gcp-standard/11-iam-and-infra.md`, "Ongoing operations".
````

**Done when.** Every item in "Definition of done" is true and the final report is delivered.

## Phase 9 — Hand-off (led by the human)

The agent's work stops at a pushed branch and a report. The remaining steps need credentials, money or a decision, so the human
leads them and the agent only helps.

1. **Deploy** by the runbook in `11-iam-and-infra.md` (rows 1 to 10): the human-only steps, scripts 10 to 60 in order, the first
   merge to `main`, the first administrator.
2. **Verify** with `13-checklists-and-pitfalls.md`, "Verify after the first deploy". Every item the documents mark as "verify on the
   first deploy" is on that list, and each needs real evidence.
3. **Rehearse the data import** on a copy: clone the instance to a point in time (`11-iam-and-infra.md`, "Back up and restore"), or
   use a scratch database; run the import tool without `--apply`, then with it; compare the counts with the source; sign in as an
   imported person through "Forgot password".
4. **Cut over.** Announce; freeze writes in the source; take the final export; run the import against production; smoke-test the
   deployed site with a real account; switch the address people use (link, DNS or redirect); send the invitation message.
5. **Retire the source** only after an agreed period of read-only operation: decommission it and rotate every credential it ever
   held, including any the phase 0 scan found.
6. **Feed back.** Send the variances and any defect found in the standard to its owner, so that the next conversion starts from a
   better baseline.

## Reference tables

### What each part of the source becomes

| The source has | The target has | Read |
|----------------|----------------|------|
| Routes or controllers (Flask, Django, Express, Rails, Spring, ASP.NET, PHP) | One FastAPI router per capability in `midtier/app/api/` | `08-auth-ops-and-example.md`, "Adding a feature" |
| An ORM and its automatic migrations (SQLAlchemy, Django, ActiveRecord, Prisma, Hibernate, Entity Framework) | Hand-written SQL migrations and `asyncpg` queries with bound parameters. The ORM models are the specification, not code to port | `04-backend-postgres.md`, DB-2 |
| SQLite, MySQL, MongoDB, Firestore, DynamoDB or a spreadsheet as the database | PostgreSQL tables and a one-off import. A store that does not map to tables is a stop-and-ask trigger | the data-type map below; phases 3 and 6 |
| Its own login, sessions, JWTs, a shared PIN, basic authentication, an identity vendor's SDK | The standard's accounts, opaque sessions and permissions; none of the old code stays | `05-auth-spec.md`; phase 6 |
| Server-side templates | React routes and components (D1) | `02-frontend.md`; phase 5 |
| A UI kit, a CSS framework, CSS-in-JS, a state library | `react-bootstrap`, Bootstrap utilities and SCSS, React state and context | `02-frontend.md`, "What to do with the source application's UI" |
| Celery, RQ, cron, APScheduler, `BackgroundTasks`, threads, a queue | Inline work with a timeout, or a task in `TASKS` (`app/jobs/worker.py`) that the worker job runs on a Cloud Scheduler schedule. A real queue is a stop-and-ask trigger | MT-11; `12-cicd.md`, "Schema changes without downtime" |
| Redis or Memcached | Nothing, or a PostgreSQL table. Ask when it holds state that matters | MT-4 |
| Uploads, generated files, anything written to disk | Ask: Cloud Run's filesystem is ephemeral and Cloud Storage is not part of the baseline | stop-and-ask |
| WebSockets or server-sent events | A streaming response from a generator; the browser reads it with `fetch` and a `ReadableStream`. Two-way real time is a stop-and-ask trigger | MT-6; phase 5 |
| `.env` files, configuration modules, constants | A field of `Settings`, a line of `infra/prod.env`, or a Secret Manager secret | MT-3; IN-6; phase 7 |
| Its tests | `unittest` against real PostgreSQL, and Playwright. Port the cases, not the code | `10-testing.md` |
| A Dockerfile, a docker-compose file, a Procfile, an `app.yaml`, other CI files | Read them for the facts they hold (system packages, variables, commands), then drop them: the target has `midtier/Dockerfile`, `backend/docker-compose.yml` (a local database only) and `.github/workflows/deploy.yml` | `11-iam-and-infra.md`; `12-cicd.md` |

### Data-type map

Names are `snake_case`, tables are plural, and constraints and indexes are named (`<table>_<columns>_key`, `_idx`, `_fkey`,
`_check`). No extension is needed or allowed without a decision (DB-1).

| The source has | The target has |
|----------------|----------------|
| Auto-increment integer key | `bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY`. When something outside the database still holds the old ids, keep them in a `legacy_id bigint` column with a unique constraint. An import that must keep the old values inserts with `OVERRIDING SYSTEM VALUE` and then runs `SELECT setval(pg_get_serial_sequence('app.<table>', 'id'), (SELECT max(id) FROM app.<table>))` |
| UUID key | The same identity key by default. `uuid PRIMARY KEY DEFAULT gen_random_uuid()` only where the id is exposed and must not be guessable (as `auth.users` does) |
| `varchar(n)`, string, text | `text` with `CHECK (char_length(col) BETWEEN a AND n)`, the same limit as the Pydantic model |
| Short codes (country, currency) | `text` with a `CHECK` on the format, for example `col ~ '^[A-Z]{2}$'` |
| Integer, long | `integer`, or `bigint` for counters that can pass two billion |
| Float, double | `double precision` for measurements, **never for money** |
| Decimal, currency | `numeric(precision, scale)`, never `money` or a float. Keep the source's rounding rule and write it down (CV-6) |
| Boolean, `tinyint(1)`, `"Y"/"N"` | `boolean NOT NULL DEFAULT false` |
| Date | `date` |
| Date-time, timestamp, naive or zoned | `timestamptz`. A naive value is not UTC: find out which zone the source used and convert explicitly in the import. The API sends ISO 8601 with a zone |
| Time of day, duration | `time`; `interval` or whole seconds in an integer |
| Enum, status string | `text` with `CHECK (col IN ('a', 'b'))`; a lookup table only when people edit the list. Widening the list later is one release (expand/contract, `12-cicd.md`) |
| JSON, dict, document | `jsonb` with `CHECK (jsonb_typeof(col) = 'object')` (or `'array'`). Normalise any field that is filtered or joined on |
| List of scalars | An array column only for a short list that is never queried by element; otherwise a child table |
| One-to-many | A child table with `parent_id bigint NOT NULL REFERENCES app.parent (id) ON DELETE CASCADE` and an index that starts with `parent_id` |
| Many-to-many | A join table with a composite primary key and an index on the second column |
| A row a person owns | `owner_id uuid NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE` and an index that starts with it (AU-16) |
| Soft delete | `deleted_at timestamptz` only if someone can still see or restore deleted rows; otherwise delete the row |
| E-mail address, user name, password hash, session or reset tokens | Not in `app.*`. The account lives in `auth.users`; link to it by `auth.users.id` |
| Binary data, images, documents | Not in the database. Ask |
| Full-text search, geographic or vector data | Outside the baseline. Ask |

### Authorization mapping

Turns the source's access rules into roles and permissions (phases 3 and 6). It is a design step: write the result into section 4 of
the plan and get it approved before any code depends on it.

1. **List every access decision in the source:** role names and flags (`is_admin`, `is_staff`, `role == "editor"`), decorators and
   middleware (`@login_required`, `[Authorize(Roles = …)]`, `can?`), policies, row rules ("only the author edits") and the endpoints
   that need no sign-in. For each, write who may do which action on which resource.
2. **Name the permissions** `resource.action`: lower-case letters and underscores either side of one dot, **no digits and no
   hyphens** (the database refuses anything that does not match `^[a-z_]+\.[a-z_]+$`). `invoices.read`, `invoices.write`,
   `invoices.approve`. One permission per distinct decision; two routes that decide the same thing share one.
3. **Keep "may use the feature" and "owns the row" apart.** A permission says a person may use the feature; ownership (`owner_id`,
   AU-16) says which rows. "People edit their own posts" is `posts.write` plus the `owner_id` condition, not a permission per post.
   "Editors edit anyone's posts" is a **new** permission (`posts.moderate`) that the route checks in addition, with its own tests;
   never widen the owner condition silently.
4. **Group permissions into roles** (`^[a-z][a-z0-9_]{0,49}$`). Reuse `user` (every new account gets it) and `admin`, and add a
   role only for a real job (`editor`, `approver`). Roles do not inherit: a role that should include another's powers is granted
   those permissions explicitly. Setting a person's roles through the admin API **replaces** them, so an administrator who is
   also meant to use the product either keeps `user` or has the permission granted to `admin` as well.
5. **Map the source's roles** in the plan:

   | Source role or flag | Standard role | Permissions | Note |
   |---------------------|---------------|-------------|------|

   `is_admin` becomes `admin` only if it means "manages accounts" (`users.read`, `users.manage`); "may approve invoices" is a
   business permission. A source role the table does not mention is never dropped silently.
6. **Write it as a migration** in the pattern of `003_example_notes.sql`: `INSERT INTO auth.roles (name, description)` for a new
   role, `INSERT INTO auth.permissions (name, description)`, and `INSERT INTO auth.role_permissions (role_id, permission_id)
   SELECT … WHERE r.name IN (…)`. A permission reaches a role only through such a row.
7. **Guard and test every route** (phase 4): `require_permission("resource.action")` and the three tests of TS-5 (anonymous 401,
   signed in without the permission 403, another person's row 404). A route is added to the `PUBLIC` list of `test_authorization.py`
   only when it truly needs no sign-in, with a reason in the plan.
8. **Sharing is not in the standard.** Teams, organisations, per-object grants and delegated access are outside it
   (`05-auth-spec.md`, 6). Do not express them as roles; propose a data model (membership tables, permission checks inside the SQL)
   to the human first.

## Stop-and-ask triggers

When one of these fires, stop the work that depends on it, ask, and keep working on what does not (CV-10). Bring the question in
this form, so that the answer is one line:

```text
Question: <what must be decided>
Why it matters: <the consequence, in one sentence>
Options: A (recommended) <what and what it costs>; B <what and what it costs>
If nobody answers: <what you will do, recorded in the plan as "assumed">
```

| Trigger | Why it needs a person |
|---------|-----------------------|
| The source renders its pages on the server, or depends on search ranking, link previews or use without scripts | D1: Firebase Hosting serves static files |
| Accounts belong to organisations, teams or tenants; people share data; per-object grants; delegated access | Not in the standard (`05-auth-spec.md`, 6); a data model and an authorization design are needed first |
| Files, images, uploads, generated documents, any blob | Cloud Run's filesystem is ephemeral (MT-4) and Cloud Storage is outside the baseline |
| Queues, work that must continue after the response, jobs longer than the worker's 300 s, a schedule other than the nightly purge | New jobs touch `deploy.sh`, script 50, the deployer's grants and the permission preflight (phase 7) |
| A data store that does not map to tables: documents of irregular shape, a graph, time series, a search index, a cache that holds state | The data model is a design decision, not a translation |
| WebSockets or other two-way real time | Streaming responses are covered; two-way channels are not |
| Payment cards, health or other regulated or especially sensitive personal data | Compliance duties go beyond this standard |
| Single sign-on, LDAP, SAML, another OIDC provider, multi-factor authentication, passkeys | Listed as not included (`05-auth-spec.md`, 10) |
| API keys, service accounts or other machine clients | Different problem (`05-auth-spec.md`, 10); never reuse user sessions |
| Heavy native dependencies or hardware: GPUs, ffmpeg, OCR engines, headless browsers; more than the 512 MiB and one CPU of the baseline container | Changes the image, the cost and the cold start |
| A request that must run longer than 60 s through Firebase Hosting, or longer than 60 minutes anywhere | Hosting cuts proxied requests off at 60 s; Cloud Run allows at most 60 minutes |
| A second environment (D7), a shared Cloud SQL instance (D2), other sizes (D6), a custom domain | Each doubles or changes the human steps and the cost |
| A GCP service the baseline does not use: Pub/Sub, Cloud Tasks, Cloud Storage, BigQuery, Memorystore, Firestore, Vertex AI | New IAM, new scripts, new cost |
| A data volume or traffic that does not fit the chosen tier (DB-11 arithmetic) | Money and availability |
| A change to authentication or authorization behaviour: password rules, lifetimes, rate limits, role semantics | CV-8: only through a variance |
| Any conflict with a requirement ID | CV-4: a variance with an approver |
| Behaviour of the source you cannot determine, or an access rule that is not clear | CV-6: a guess in authorization or money code is a defect |
| A secret found in the source or in a file you were about to copy; a licence question | CV-2 and CV-11 |
| The wish to skip, delete or weaken a test, a lint rule, a limit or a CI check to make something pass | CV-4 and CV-9: the fault is in the code, the environment or the standard, and the human must hear about it |

## Definition of done

Every line names a command or a file to look at, and the final report quotes the result. A line that cannot be satisfied means the
work is not done: say so, with the cause.

1. **Plan.** `docs/conversion-plan.md` is approved, or says "defaults assumed" and lists the open items. Every capability is ported
   or deferred with the human's agreement, and every variance names a requirement ID and an approver.
2. **Lint.** In `midtier/`: `ruff check . && ruff check --config ruff.toml ../scripts` prints "All checks passed!" twice.
3. **Mid-tier tests.** In `midtier/`: `python -m unittest discover -s tests -t . -v` ends with `OK` and shows no `skipped=` (CV-9).
   Report the number of tests and compare it with the baseline run of phase 2; fewer tests are explained only by the retired notes
   example.
4. **Frontend.** In `frontend/`: `npm run build` and `npm test` pass, and exactly one test is skipped, "Firebase Hosting sends the
   security headers", which needs the deployed site.
5. **Scripts.** `python3 -m unittest discover -s scripts -v` passes. Two tests in `test_rename_app.py` skip depending on the system:
   the symbolic-link test where symbolic links are forbidden (a Windows privilege limit), and the junction test everywhere
   except Windows. A skip like that is not a defect; report it as skipped.
6. **Deployment files.** `bash infra/deploy.sh validate` prints `valid:` and the file name; `bash -n infra/*.sh` is silent;
   `shellcheck infra/*.sh` and `actionlint` are silent, or are reported as not installed. Nothing in the cloud was touched (CV-5).
7. **Authorization.** `DefaultDenyTests` and `PermissionTests` pass without having been edited to make them pass. Every new route
   has `require_permission` and the three tests of TS-5, or is on the `PUBLIC` list with a reason.
8. **The source's authentication is gone.** A search for its library, module and cookie names (listed in the plan) finds nothing in
   the target. Shared PINs and `localStorage` gates count.
9. **No sample names remain.** Both commands print nothing (`git grep` also exits 1):

   ```bash
   git grep -n -I -e myapp -e MyApp -e my-gcp-project -- . ':!docs/gcp-standard' ':!scripts/rename_app.py' ':!scripts/test_rename_app.py'
   git ls-files | grep -Ei 'myapp|my-gcp-project'
   ```

   A value of your own that merely contains one of those words, such as a project id `myapp-prod`, is not a leftover. The notes
   example is retired, or kept on purpose and recorded in the plan.
10. **No secrets.** The phase 0 searches, run on the target, find none; `git status` shows no `.env`, key, dump or credential
    file; the `.gitignore` of this document is in place.
11. **The tests can fail.** The mutation checks of phase 8 were run, every survivor is explained, and `git status` was clean afterwards.
12. **Documentation.** The README's commands were run as written; the plan's status, variances and open questions are current.
13. **A fresh clone passes** every suite above (phase 8, step 5).
14. **The source is unchanged.** `git -C SOURCE_PATH rev-parse HEAD` and `git -C SOURCE_PATH status --short` print what they printed
    in phase 0 (CV-1).
15. **The final report** below is delivered, with the list of what could not be verified without GCP.

## Final report template

Deliver this as a message to the human and commit it as `docs/conversion-report.md`. Quote results; do not summarise them as "all
green".

````markdown
# Conversion report: <source name> to <display name>

Target commit: <git rev-parse HEAD>   Branch: <name>   Date: <date>   Source commit and state: <hash, clean | list>

## 1. Inputs and decisions
Slug, display name, project id, repository, region. D1 to D9: the decision, who made it, or "assumed".

## 2. What was ported
| Capability | Status (ported, deferred, dropped) | Commit | Notes |
|------------|------------------------------------|--------|-------|

## 3. Test results
| Suite | Command | Passed | Failed | Skipped | Notes |
|-------|---------|--------|--------|---------|-------|
| Mid-tier (PostgreSQL <major>) | | | | | |
| Frontend build and browser tests | | | | | |
| Scripts | | | | | |
| ruff, shellcheck, actionlint, deploy.sh validate | | | | | |
Versions: Python, Node, npm, PostgreSQL, ruff, Playwright, shellcheck, actionlint.

## 4. Proof that the tests can fail
Mutation results per table of 10-testing.md and per new route family: killed or survived, and why each survivor is harmless.

## 5. Review against 05-auth-spec.md, section 11
One line per bullet: done, or what is open.

## 6. Variances
| # | Requirement ID | Reason | Approved by |
|---|----------------|--------|-------------|

## 7. Open questions and assumed decisions

## 8. Secrets and human steps still open
Names of every secret the human must create (never a value). The runbook rows not yet done (11-iam-and-infra.md).

## 9. Findings about the source
Anything the human must know: credentials found by the scan (path and rule only; rotate them), unpinned or vulnerable
dependencies, licence questions, behaviour you could not determine.

## 10. Not verified without GCP
Every item of 13-checklists-and-pitfalls.md, "Verify after the first deploy", marked "not run".

## 11. Fresh clone
The commands run in the clean clone and their results.
````

## Files

These four files complete the baseline. They belong to no other document, and the extractor writes them with the rest (phase 2).
The rename tool and its tests stay in the repository after the rename: the `check` job of CI runs the tests.

**File: `.gitignore`**

```gitignore
# Dependencies, build output and test results
node_modules/
dist/
dist-e2e/
test-results/
playwright-report/
.firebase/
firebase-debug.log

# Python
.venv/
__pycache__/
*.pyc
.ruff_cache/

# Local configuration and files the tests generate. The *.example files and frontend/.env.e2e are committed.
.env
.env.local
.env.*.local
midtier/.outbox/
midtier/.e2e-outbox/

# Credentials must never be committed (the scan in phase 0 looks for the same names)
*.pem
*.key
*.p12
*.pfx
*.tfstate
*.tfstate.*
id_rsa*
*credentials*.json
*service-account*.json
*serviceaccount*.json

# Editors and operating systems
.DS_Store
Thumbs.db
```

**File: `.gitattributes`**

```gitattributes
# Text is stored with LF; Git converts on checkout where a platform needs another ending.
* text=auto

# These must be LF in the working tree on every platform: bash, Docker and shellcheck reject a carriage return.
*.sh text eol=lf
*.env text eol=lf
.shellcheckrc text eol=lf
Dockerfile text eol=lf
```

**File: `scripts/rename_app.py`**

```python
"""Rename the sample application in this repository to the real one.

Standard library only. docs/gcp-standard/README.md ("Rename procedure") says when to run it. The baseline is
written for a sample application. In every text file of the repository, outside docs/gcp-standard/ and outside
this tool and its tests, this replaces

    my-gcp-project  with  --project   the GCP project id
    MyApp           with  --name      the display name
    myapp           with  --slug      the slug (service, database, role, secret and image names)

    python scripts/rename_app.py --slug billing --name "Billing Portal" --project acme-billing --dry-run
    python scripts/rename_app.py --slug billing --name "Billing Portal" --project acme-billing

The values are checked before anything is written. Replacement is a single pass, so a value that contains a
sample word is never replaced again. Symbolic links and Windows junctions are not followed. A file the tool
cannot edit safely is listed and left unchanged, and the exit status is then 1.
"""

import argparse
import os
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

SAMPLE_SLUG = "myapp"
SAMPLE_NAME = "MyApp"
SAMPLE_PROJECT = "my-gcp-project"
TOKEN = re.compile("|".join(re.escape(word) for word in (SAMPLE_PROJECT, SAMPLE_NAME, SAMPLE_SLUG)))

SLUG = re.compile(r"[a-z][a-z0-9]{2,15}")
PROJECT = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .-]{0,38}[A-Za-z0-9.]")

SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "dist",
        "dist-e2e",
        "__pycache__",
        "test-results",
        "playwright-report",
        ".outbox",
        ".e2e-outbox",
        ".ruff_cache",
        ".firebase",
    }
)
SKIP_PATHS = frozenset({"docs/gcp-standard", "scripts/rename_app.py", "scripts/test_rename_app.py"})
MAX_BYTES = 1_000_000
BINARY_PREFIX = 8000  # a NUL byte in the first 8000 bytes marks a file as binary, as Git decides it

NEXT_STEPS = """Next: set GITHUB_REPO in infra/config.sh and review infra/prod.env, then search for leftovers
(docs/gcp-standard/01-conversion-playbook.md, phase 2)."""


def valid(pattern: re.Pattern[str], what: str, rule: str, sample: str) -> Callable[[str], str]:
    def convert(value: str) -> str:
        # fullmatch, not a `$` anchor: `$` would accept a trailing newline
        if pattern.fullmatch(value) is None:
            raise argparse.ArgumentTypeError(f"{value!r} is not a valid {what} ({rule})")
        if value == sample:
            raise argparse.ArgumentTypeError(f"{value!r} is the sample {what}; give the application's own")
        return value

    return convert


def candidate_files(root: Path) -> Iterator[tuple[Path, str]]:
    """Every file below root outside the skipped folders and paths, as (path, relative path with '/')."""
    for folder, dirs, files in os.walk(root):
        here = Path(folder).relative_to(root).as_posix()
        prefix = "" if here == "." else here + "/"
        # os.walk does not descend into a symbolic link, but it does into a Windows junction
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in SKIP_DIRS
            and prefix + name not in SKIP_PATHS
            and not (Path(folder) / name).is_junction()
        )
        for name in sorted(files):
            if name != ".git" and prefix + name not in SKIP_PATHS:
                yield Path(folder) / name, prefix + name


def rewrite(path: Path, replace: Callable[[re.Match[str]], str], write: bool) -> tuple[int, str]:
    """Replace the sample words in one file: (replacements, problem). A problem means it was left alone."""
    if path.is_symlink() or not path.is_file():
        return 0, ""
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_BYTES + 1)
        if b"\0" in data[:BINARY_PREFIX]:
            return 0, ""
        if len(data) > MAX_BYTES:
            return 0, "NOT SCANNED (larger than 1 MB; edit by hand if it needs renaming)"
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            if TOKEN.search(data.decode("latin-1")):
                return 0, "NOT RENAMED (not UTF-8; edit by hand)"
            return 0, ""
        renamed, count = TOKEN.subn(replace, text)
        if count and write:
            path.write_bytes(renamed.encode("utf-8"))
        return count, ""
    except OSError as error:
        return 0, f"NOT RENAMED ({error.strerror or error}; edit by hand)"


def plural(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--slug",
        required=True,
        type=valid(SLUG, "slug", "3-16 lower-case letters or digits, starting with a letter", SAMPLE_SLUG),
        help="for example billing",
    )
    parser.add_argument(
        "--name",
        required=True,
        type=valid(NAME, "display name", "2-40 characters: letters, digits, spaces, . and -", SAMPLE_NAME),
        help='for example "Billing Portal"',
    )
    parser.add_argument(
        "--project",
        required=True,
        type=valid(PROJECT, "project id", "6-30 lower-case letters, digits and hyphens", SAMPLE_PROJECT),
        help="for example acme-billing",
    )
    parser.add_argument("--dry-run", action="store_true", help="list what would change and write nothing")
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1], help=argparse.SUPPRESS
    )
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        parser.error(f"{args.root} is not a directory")

    values = {SAMPLE_PROJECT: args.project, SAMPLE_NAME: args.name, SAMPLE_SLUG: args.slug}

    def replace(match: re.Match[str]) -> str:
        return values[match.group(0)]

    verb = "would change" if args.dry_run else "changed"
    files = replacements = 0
    problems: list[str] = []
    for path, relative in candidate_files(args.root.resolve()):
        count, problem = rewrite(path, replace, write=not args.dry_run)
        if problem:
            problems.append(f"{problem}: {relative}")
        if count:
            files += 1
            replacements += count
            print(f"{verb:<13} {relative} ({count})")

    for problem in problems:
        print(problem, file=sys.stderr)
    total = f"{plural(files, 'file')}, {plural(replacements, 'replacement')}"
    if not files:
        print("Nothing to rename.")
    elif args.dry_run:
        print(f"Would change {total}. Nothing was written.")
    else:
        print(f"Changed {total}.")
        print(NEXT_STEPS)
    return 1 if problems else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        # a path with an unusual character must not crash the report
        stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
```

**File: `scripts/test_rename_app.py`**

```python
"""Tests for rename_app.py. Standard library only: CI runs them before any package is installed."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import rename_app

SCRIPT = Path(rename_app.__file__).resolve()
VALUES = ["--slug", "billing", "--name", "Billing Portal", "--project", "acme-billing"]
SAMPLE_LINE = "myapp MyApp my-gcp-project\n"
RENAMED_LINE = "billing Billing Portal acme-billing\n"


class RenameTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def put(self, relative: str, content: str | bytes = SAMPLE_LINE) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
        return path

    def get(self, relative: str) -> str:
        return (self.root / relative).read_bytes().decode()

    def run_tool(self, *extra: str, values: list[str] = VALUES) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rename_app.main([*values, "--root", str(self.root), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_all_three_names_are_replaced_in_every_text_file(self):
        self.put("infra/config.sh", "APP=myapp\nPROJECT_ID=my-gcp-project\n")
        self.put("frontend/src/pages/Home.tsx", "<h1>MyApp</h1>\n")
        self.put("midtier/app/settings.py", 'db_name: str = "myapp_db"\n')
        code, out, err = self.run_tool()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.get("infra/config.sh"), "APP=billing\nPROJECT_ID=acme-billing\n")
        self.assertEqual(self.get("frontend/src/pages/Home.tsx"), "<h1>Billing Portal</h1>\n")
        self.assertEqual(self.get("midtier/app/settings.py"), 'db_name: str = "billing_db"\n')
        self.assertRegex(out, r"changed +infra/config\.sh \(2\)")
        self.assertIn("Changed 3 files, 4 replacements.", out)

    def test_a_replacement_is_never_replaced_again(self):
        self.put("a.txt", "my-gcp-project myapp MyApp\n")
        values = ["--slug", "billing", "--name", "MyApp Pro", "--project", "myapp-prod"]
        self.run_tool(values=values)
        self.assertEqual(self.get("a.txt"), "myapp-prod billing MyApp Pro\n")

    def test_line_endings_and_a_byte_order_mark_survive(self):
        self.put("windows.txt", b"myapp\r\nMyApp\r\n")
        self.put("bom.txt", b"\xef\xbb\xbfmyapp\n")
        self.put("unix.txt", b"myapp\nmyapp")
        self.run_tool()
        self.assertEqual((self.root / "windows.txt").read_bytes(), b"billing\r\nBilling Portal\r\n")
        self.assertEqual((self.root / "bom.txt").read_bytes(), b"\xef\xbb\xbfbilling\n")
        self.assertEqual((self.root / "unix.txt").read_bytes(), b"billing\nbilling")

    def test_the_standard_the_tool_and_generated_folders_are_left_alone(self):
        untouched = [
            "docs/gcp-standard/01-conversion-playbook.md",
            "docs/gcp-standard/tools/extract_blocks.py",
            "scripts/rename_app.py",
            "scripts/test_rename_app.py",
            "frontend/node_modules/pkg/index.js",
            "midtier/.venv/lib/site.py",
            "frontend/dist/index.html",
            "frontend/dist-e2e/index.html",
            "midtier/.outbox/mail.txt",
            "frontend/test-results/.last-run.json",
            ".git/config",
            "vendor/module/.git",  # the pointer file of a submodule or worktree
        ]
        for relative in untouched:
            self.put(relative)
        self.put("midtier/app/main.py")
        self.run_tool()
        for relative in untouched:
            with self.subTest(relative):
                self.assertEqual(self.get(relative), SAMPLE_LINE)
        self.assertEqual(self.get("midtier/app/main.py"), RENAMED_LINE)

    def test_files_it_cannot_edit_safely_are_reported_and_left_unchanged(self):
        binary = b"\x00\x01myapp\x02"
        self.put("logo.bin", binary)
        self.put("latin.txt", b"caf\xe9 myapp\n")
        self.put("quiet.txt", b"caf\xe9\n")
        self.put("big.txt", b"myapp\n" * 200_000)
        code, out, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertEqual((self.root / "logo.bin").read_bytes(), binary)
        self.assertEqual((self.root / "latin.txt").read_bytes(), b"caf\xe9 myapp\n")
        self.assertEqual((self.root / "big.txt").read_bytes(), b"myapp\n" * 200_000)
        self.assertIn("NOT RENAMED (not UTF-8; edit by hand): latin.txt", err)
        self.assertIn("NOT SCANNED (larger than 1 MB; edit by hand if it needs renaming): big.txt", err)
        for quiet in ("logo.bin", "quiet.txt"):
            self.assertNotIn(quiet, err)
        self.assertEqual(out, "Nothing to rename.\n")

    def test_a_file_that_cannot_be_written_is_reported_and_the_rest_continues(self):
        self.put("a.txt")
        self.put("b.txt")
        real_write = Path.write_bytes

        def write_bytes(path: Path, data: bytes) -> int:
            if path.name == "a.txt":
                raise PermissionError(13, "Permission denied")
            return real_write(path, data)

        with mock.patch.object(Path, "write_bytes", write_bytes):
            code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("NOT RENAMED (Permission denied; edit by hand): a.txt", err)
        self.assertEqual(self.get("a.txt"), SAMPLE_LINE)
        self.assertEqual(self.get("b.txt"), RENAMED_LINE)

    def test_a_dry_run_writes_nothing(self):
        self.put("a.txt")
        code, out, err = self.run_tool("--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.get("a.txt"), SAMPLE_LINE)
        self.assertRegex(out, r"would change +a\.txt \(3\)")
        self.assertIn("Would change 1 file, 3 replacements. Nothing was written.", out)

    def test_invalid_values_are_rejected_before_anything_is_written(self):
        self.put("a.txt")
        good = {"--slug": "billing", "--name": "Billing Portal", "--project": "acme-billing"}
        bad = {
            "--slug": ["Billing", "1billing", "ab", "a" * 17, "billing\n", "my app", "my_app", "myapp", ""],
            "--project": [
                "my-gcp-project",
                "Acme",
                "acme_billing",
                "acme-",
                "a-b-c",
                "a" * 31,
                "acme-billing\n",
            ],
            "--name": ['Say "hi"', "<b>", "a|b", "a,b", "x" * 41, "Billing\n", "-Billing", "A", "MyApp", ""],
        }
        for option, values in bad.items():
            for value in values:
                with self.subTest(option=option, value=value):
                    arguments = [f"{key}={value if key == option else text}" for key, text in good.items()]
                    with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                        rename_app.main([*arguments, "--root", str(self.root)])
                    self.assertEqual(caught.exception.code, 2)
                    self.assertEqual(self.get("a.txt"), SAMPLE_LINE)

    def test_a_name_with_a_dot_is_accepted(self):
        self.put("a.txt", "MyApp <no-reply@example.com>\n")
        self.run_tool(values=["--slug", "acme", "--name", "Acme Inc.", "--project", "acme-prod"])
        self.assertEqual(self.get("a.txt"), "Acme Inc. <no-reply@example.com>\n")

    def test_running_it_twice_is_harmless(self):
        self.put("a.txt")
        self.run_tool()
        code, out, err = self.run_tool()
        self.assertEqual((code, out, err), (0, "Nothing to rename.\n", ""))
        self.assertEqual(self.get("a.txt"), RENAMED_LINE)

    def test_symbolic_links_are_not_followed(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "secret.txt").write_bytes(SAMPLE_LINE.encode())
        try:
            os.symlink(outside / "secret.txt", self.root / "link.txt")
            os.symlink(outside, self.root / "linked-folder", target_is_directory=True)
        except (OSError, NotImplementedError):
            # a Windows privilege limit, not a defect
            self.skipTest("this system does not allow symbolic links")
        self.run_tool()
        self.assertEqual((outside / "secret.txt").read_bytes(), SAMPLE_LINE.encode())
        self.assertTrue((self.root / "link.txt").is_symlink())

    @unittest.skipUnless(os.name == "nt", "directory junctions exist only on Windows")
    def test_directory_junctions_are_not_followed(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "secret.txt").write_bytes(SAMPLE_LINE.encode())
        junction = self.root / "junction"
        command = ["cmd", "/c", "mklink", "/J", str(junction), str(outside)]
        if subprocess.run(command, capture_output=True, check=False).returncode:
            self.skipTest("could not create a junction")
        self.addCleanup(os.rmdir, junction)  # removes the link, never what it points to
        self.put("a.txt")
        self.run_tool()
        self.assertEqual((outside / "secret.txt").read_bytes(), SAMPLE_LINE.encode())
        self.assertEqual(self.get("a.txt"), RENAMED_LINE)

    def test_command_line(self):
        self.put("a.txt")

        def run(*arguments: str) -> subprocess.CompletedProcess[str]:
            command = [sys.executable, str(SCRIPT), *arguments, "--root", str(self.root)]
            return subprocess.run(command, capture_output=True, text=True, check=False)

        done = run(*VALUES)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(self.get("a.txt"), RENAMED_LINE)
        self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
```

