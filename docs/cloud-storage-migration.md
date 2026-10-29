# Proposed migration to Cloud SQL

Inspection date: 2026-11-03, America/Los_Angeles. Planning only: no cloud schema, data, IAM, network, or deployment changes have been applied.

## Verified current state

The signed-in Google Cloud console shows:

| Item | Current value |
|---|---|
| Project | Multi Agent Debate Room (`project-ae205225-2ad4-4410-9fd`) |
| Instance | `debate-db`, running, region `us-west1`, zone `us-west1-b` |
| Engine | PostgreSQL 18.6, Enterprise edition |
| Capacity | 1 vCPU, 1.7 GB RAM, 10 GB SSD allocation, automatic storage increase |
| Availability | Single zone |
| Databases listed | `postgres`, `research_db` |
| Built-in users offered by Studio | `app_user`, `postgres` |
| Recovery | Automated backups and point-in-time recovery enabled |
| IAM database authentication flag | Enabled on the instance |
| Connectivity | Public IP enabled, private IP disabled |

The current signed-in account cannot select IAM authentication in Studio. Studio requires a database login to inspect schemas/tables. **Table names, contents, database grants, and actual application connection access are not yet verified.** An existing database is not evidence of an empty database. Do not overwrite or adopt existing objects without inspecting them.

The application currently has no implemented PostgreSQL persistence. `asyncpg` is already a dependency, but evaluation storage uses atomic JSON replacement and machine-local file locks in `backend/evaluation.py`. The existing connection planning document names `research_db`, but is not a deployed connection.

At inspection, local storage contained 22 run JSON files (17 completed, four pending, one marked running), approximately 122 MB of run data, three saved samples, and about 7,984 saved attempt records. The normalized dataset cache is approximately 10 MB; total evaluation files including caches are approximately 143 MB. These counts can grow during active runs.

## Proposed storage layout

Use a new application schema, provisionally `evaluation`, after checking the existing database. Preserve existing run/question/sample identifiers, hashes, prompt versions, and scoring history. Use ordinary columns for identifiers, relationships, timestamps, status, and commonly queried totals; use JSONB for variable model settings, token usage, provider metadata, and original request/response payloads.

| Tables / logical records | Purpose |
|---|---|
| Dataset versions and immutable question snapshots | Revision, normalization, exact option order, snapshot hashes, grading keys |
| Samples and ordered sample questions | Reproduce the exact selected questions and ordering |
| Runs | Model/role settings, prompt and parser versions, status, source/baseline links |
| Attempts | Append-only model requests, responses, errors, usage, provider identity, latency |
| Debate turns | Per-stage checkpoints, selected choices, validity, visible argument history |
| Question results | One current scored result per run/question, including agreement/judge resolution |
| Scoring audit records | Preserve recorded parser corrections and previous values |
| Sequences and sequence entries | Preserve Qwen-then-GPT dependencies and queue state |

Avoid rewriting an entire large run JSON object on every turn. Persist the changed attempt, turn, result, and counters together in a short database transaction. Do not hold a database connection while waiting for a model response. Retain raw payloads for faithful exports and auditing; keep answer keys out of model request construction through the existing allowlisted prompt builder.

Replace file locks with database-backed run ownership/leases and unique stage/attempt identifiers. Reject duplicate launches and preserve checkpoint-based resumption. A crash between a provider response and its checkpoint can still make request billing ambiguous; do not claim exactly-once external model calls.

## Migration sequence

1. Authenticate to Studio and inspect existing non-system schemas, tables, columns, keys, counts, sizes, owners, and app-user privileges using read-only queries. Confirm the Cloud Run service/job configuration and database connectivity separately.
2. Add a storage interface behind the existing evaluation API and engine. Keep the local file backend available while implementing and testing the PostgreSQL adapter. Use versioned, additive schema migrations.
3. Create an import command with a dry-run report. Import completed runs first, preserving raw originals, settings, hashes, attempts, final scores, invalids, error history, and reused-transcript provenance. Do not rerun model inference or silently rescore answers.
4. Make imports repeatable using stable IDs and per-record/import checksums. Identical records can be skipped; conflicting existing IDs need an explicit review, not an overwrite. Commit each imported run transactionally.
5. Validate question ID/order/hash equality, run/attempt/turn/result counts, correct/invalid/error totals, token totals, and representative JSON exports against local files. Reconstruct paired comparisons and verify the saved figures exactly.
6. For active runs, let them finish or briefly pause at a checkpoint for a final incremental import and storage cutover. Retain an immutable archive of the original JSON files and a database backup. Switch new runs to PostgreSQL only after validation; keep rollback possible.

## Cloud execution is a separate necessary step

Moving storage alone will **not** keep a laptop-hosted Python process running when the lid closes. To make experiments independent of the laptop, run the same evaluation engine in a Cloud Run Job that reads run IDs from Cloud SQL and checkpoints progress there. Keep the web API responsible for creating runs and displaying/pause/resume controls.

The repository's current worker only prints a deployment-test success message; its deployment task timeout is 60 seconds. It is not yet an evaluation worker. It needs a run-ID entry point, database access, provider secrets, a suitable long task timeout, and tested resumption before replacing the local queue. Start with one job task per evaluation and bounded internal model concurrency; save sequence dependencies in the database so the next run can start after the first completes. Set retries deliberately and rely on checkpoints/leases rather than restarting a paid run from scratch.

Connect Cloud Run to the existing instance through the supported Cloud SQL integration/connector. Confirm the runtime service identity's access and the database user's scoped grants. Use Secret Manager for built-in credentials/provider keys, or verified IAM database authentication where configured. Start with a small connection pool; increase only after measuring load on this small instance. Put database migrations under a separate migration identity rather than granting the runtime schema-administration rights.

The frontend should continue talking to the API rather than connecting directly to PostgreSQL. Before hosting model-backed run controls, require authenticated/authorized access; a public health endpoint is not sufficient authorization for paid experiment execution or private transcript access.

## Suggested first milestone

Prove read-only connectivity, then import one completed small run into a separate schema and verify its scores/export exactly. After that, backfill all completed experiments, implement per-turn database writes, and test one small cloud-worker evaluation before moving 500-question runs.

References: [Cloud Run to Cloud SQL](https://docs.cloud.google.com/sql/docs/postgres/connect-run), [Cloud Run Jobs](https://docs.cloud.google.com/run/docs/create-jobs). Runtime and schema changes are proposed here, not applied.
