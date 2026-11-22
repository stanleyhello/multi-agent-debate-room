# Software Requirements Specification

## 1. Introduction

### 1.1 Purpose

This specification describes the current behavior and constraints of the
Multi-Agent Debate Room. It is a baseline SRS for the application in this
repository, not a proposal that assumes unfinished features already work.
Functional requirements are labeled **Implemented**, **Partial**, or
**Prototype** to distinguish operational behavior from visible but incomplete
UI.

### 1.2 Product scope

The application is a browser-based research platform for running discussions
between language-model agents and evaluating model performance across debate,
question-answering, and forecasting tasks. It includes a React single-page
application, a FastAPI backend, external model-provider integrations, and
backend-managed research data.

### 1.3 Intended users

- **Researcher:** configures debates and evaluation runs, reviews results, and
  downloads research data.
- **Participant:** enters a question and views a live debate or collaborative
  discussion.
- **Administrator/developer:** configures provider credentials, the site PIN,
  datasets, and deployment settings.

## 2. Overall description

### 2.1 Product functions

The application provides:

1. PIN-gated access to browser pages.
2. Streaming, multi-agent debate and collaborative discussion.
3. MMLU-Pro and generated-question evaluation workflows.
4. BTF-3 forecasting pilots.
5. Debate transcript analysis and research information pages.
6. Backend endpoints for health checks and saved debate-run retrieval.

### 2.2 Operating environment and dependencies

- The frontend is a React SPA built with Vite and React Router.
- The backend is a Python FastAPI service.
- Model inference and question generation require configured external-provider
  credentials. The app supports the providers/models configured by the backend
  and frontend.
- Debate-run persistence depends on the configured database. Evaluation and
  forecasting records use backend-managed file storage.
- The production host must route SPA paths to the frontend entry document.
- Provider availability, quotas, context limits, and latency are external
  dependencies and are not controlled by the application.

### 2.3 User-facing access limitation

The current login accepts a shared site PIN and stores an `authed` flag in
browser local storage. This controls frontend page access only; it does not
issue a server-authenticated session or protect API endpoints. The PIN gate
must not be treated as authorization for sensitive data or operations.

## 3. Functional requirements

### 3.1 Access and navigation

- **FR-01 — PIN gate (Implemented):** The system shall allow a visitor to submit
  the configured site PIN. A successful response shall allow the browser to
  access gated pages; an incorrect PIN or unavailable backend shall display an
  error.
- **FR-02 — Remembered browser access (Implemented):** The frontend shall
  remember successful access across reloads using browser local storage.
- **FR-03 — Page navigation (Implemented):** The application shall provide
  navigation to debate, collaboration, MMLU, 50/50, forecasting, findings, and
  archive pages, with legacy route redirects where configured.

### 3.2 Debate and collaboration

- **FR-04 — Configure a debate (Implemented):** A user shall be able to enter a
  question or proposition of up to 10,000 characters; select 1–20 rounds, a
  first speaker, and models for Agent A, Agent B, and the judge; set an argument
  word-limit instruction; and edit role prompts.
- **FR-05 — Run debate (Implemented):** The backend shall execute opposing
  agents in the configured order, stream completed contributions to the
  browser, and request a judge verdict only after the debate turns complete.
  The word limit is a prompt instruction and is not a guaranteed output cap.
- **FR-06 — Show progress and errors (Implemented):** The browser shall display
  completed transcript entries and provider/model information as available.
  On an error, it shall retain already received contributions and report the
  failure. Rate-limited debate turns may be retried; an incomplete debate shall
  not be presented as having a completed judge verdict.
- **FR-07 — Analyze a completed debate (Implemented):** After a completed
  enhanced debate with a verdict, the user shall be able to review its
  transcript, verdict, response count, whitespace-based word count, and
  reported token usage. The analysis is a local summary, not a new model call
  or a fact-check.
- **FR-08 — Collaborative discussion (Implemented):** A user shall be able to
  start a collaboration using two selected agents and a configured maximum
  number of rounds. The system shall stream contributions and report consensus,
  non-consensus at the round limit, or an error. This flow does not use a
  winner-judge.
- **FR-09 — Debate run retrieval (Partial):** The backend shall expose paginated
  debate-run listing and run-detail endpoints. The database persistence path is
  best-effort; the visible Debate Archive page is currently a static prototype
  and does not provide operational archive browsing, rename, or delete actions.
- **FR-10 — Run lifecycle (Implemented):** Debate configuration and transcript
  state in the browser shall survive navigation among the enhanced workflow's
  configuration, room, and analysis pages, but not a reload or navigation out
  of that workflow. Leaving a running browser flow cancels its active request.

### 3.3 MMLU-Pro evaluation

- **FR-11 — Prepare an evaluation (Implemented):** A researcher shall be able
  to import/cache MMLU-Pro, select a model, subject, sample size and seed,
  temperature, output limit, concurrency, and answer format, then prepare a
  fixed question sample without making inference calls.
- **FR-12 — Evaluation modes (Implemented):** The system shall support
  single-agent, debate, convergence, and independent-voting evaluation modes
  on saved question samples.
- **FR-13 — Score results (Implemented):** For scored MMLU-Pro runs, the system
  shall compare valid final answers with the hidden answer key, report accuracy
  and supporting counts, and count invalid or truncated answers as incorrect.
  Provider errors and pending questions shall be reported separately rather
  than scored as answers.
- **FR-14 — Resume and compare runs (Implemented):** Researchers shall be able
  to inspect saved runs, pause scheduling, resume unfinished or failed
  questions, compare eligible runs against a baseline, and reuse saved samples.
  Completed results shall not be requested again during resume.
- **FR-15 — Export (Implemented):** Researchers shall be able to download run
  results and question-sample data in JSON. Exports shall include the recorded
  protocol/run metadata and attempt information supported by the run.

### 3.4 Generated-question 50/50 evaluation

- **FR-16 — Generate candidate questions (Implemented):** A researcher shall
  be able to request 1–12,000 generated questions by category and researcher
  guidance. The browser shall generate larger sets in batches, report progress,
  and allow cancellation of further batches.
- **FR-17 — Validate generated sets (Implemented):** The backend shall validate
  generated question fields and reject malformed, duplicate, or incomplete
  batches instead of returning mock or partial success data.
- **FR-18 — Evaluate generated questions (Implemented):** The researcher shall
  be able to evaluate generated question samples with single-agent, debate,
  convergence, or voting modes; configure model and evaluation settings; and
  prepare a sample without starting inference.
- **FR-19 — Report unscored outcomes (Implemented):** The system shall treat
  opposing positions A and B as choices, not a correct answer. It shall report
  selection counts/rates, validity, agreement, and other applicable run
  metrics, without presenting accuracy. A/B rates are based on valid final
  selections; the valid rate uses the full sample.
- **FR-20 — Browse and export generated sets (Implemented):** A researcher
  shall be able to browse completed question sets with pagination and expand
  question details, and download the displayed set as CSV or JSON.
- **FR-21 — Communicate research limitations (Implemented):** The system and
  documentation shall not represent generated balance rationales or
  deduplication as proof of semantic uniqueness, factual soundness, or equal
  argumentative strength.

### 3.5 Forecasting evaluation

- **FR-22 — Prepare a forecasting pilot (Implemented):** A researcher shall be
  able to select a BTF-3 question sample or create one using a count and seed,
  then configure the supported forecasting model, settings, and execution
  method.
- **FR-23 — Forecasting methods (Implemented):** The system shall support
  single-agent forecasts, independent-agent averaging, and revision followed
  by averaging. Forecasts shall use the supplied historical background and
  shall not browse the web.
- **FR-24 — Forecast results (Implemented):** The system shall display saved
  forecasts, explanations, outcomes when available, Brier scores, validity,
  run status, and recorded usage/cost information. Live paid execution shall
  remain disabled unless enabled by backend configuration.
- **FR-25 — Resume and export forecasting runs (Implemented):** Researchers
  shall be able to inspect saved runs, resume eligible interrupted or failed
  runs, and download run data in JSON.

### 3.6 Informational and health functions

- **FR-26 — Research information (Implemented):** The application shall
  display the research manuscript/findings, FAQ, and other configured
  informational pages. Research content shall not be automatically modified
  by interactive debate runs.
- **FR-27 — Contact (Prototype):** A contact page may be reached directly, but
  its form is disabled until its service and submission workflow are
  implemented.
- **FR-28 — Health checks (Implemented):** The backend shall expose service and
  database health endpoints for operational checks.

## 4. Data requirements

- **DR-01:** A debate record may include its question, run status, format,
  participants/models, ordered messages, prompts, judgment, token usage,
  latency, and cost when available.
- **DR-02:** Evaluation runs shall retain the question snapshot, settings,
  protocol/version, attempts, responses, results, and relevant dataset/sample
  provenance needed to review or resume a run.
- **DR-03:** Forecasting samples and runs shall retain their manifest,
  configuration, forecasts, attempts, and scoring data. Truth/scoring data
  shall remain backend-side and shall not be included in model prompts.
- **DR-04:** Generated question sets shall retain their set metadata,
  categories, opposing positions, and balance rationale. The rationale shall
  be excluded from evaluation-model prompts.
- **DR-05:** Storage durability depends on backend database and filesystem
  configuration. Browser-only debate workflow state is not durable across a
  page reload.

## 5. External interface requirements

- **UI:** Browser-based, English-language SPA with forms, navigation,
  streaming transcripts, run status, result tables, and downloads.
- **Backend API:** JSON request/response endpoints and newline-delimited JSON
  streaming for debates. Evaluation, forecasting, health, login, and debate
  retrieval use HTTP APIs.
- **Model services:** The backend shall send configured prompts and settings to
  supported provider APIs and surface provider/configuration errors without
  exposing credentials.
- **Datasets and storage:** MMLU-Pro is imported from its published dataset
  source; BTF-3 is loaded by the backend. Debate persistence uses the
  configured database; evaluation and forecasting persistence use backend
  storage directories.

## 6. Non-functional requirements

- **NFR-01 — Correctness:** The system shall validate inputs and model outputs
  before using them for scoring. Invalid or incomplete outputs shall not be
  silently converted to successful answers.
- **NFR-02 — Responsiveness:** Long-running model workflows shall expose
  progress/results as they become available where streaming or polling is
  implemented. Provider and dataset latency is outside the application's
  control.
- **NFR-03 — Resilience:** Resumable evaluation workflows shall preserve
  completed work and avoid repeating completed questions on resume. Provider
  failures shall be distinguishable from invalid model answers.
- **NFR-04 — Configuration security:** Provider keys and the site PIN shall be
  configured on the backend, not exposed through frontend build-time
  environment variables or committed source files.
- **NFR-05 — Access-control limitation:** The current shared-PIN/local-storage
  page gate is not server-side authentication. API authorization and
  per-user access control are not currently provided.
- **NFR-06 — Portability:** The frontend shall support direct SPA routes when
  deployed behind a host configured to rewrite application paths to the SPA
  entry point.
- **NFR-07 — Interpretability:** Result views and exports shall distinguish
  invalid, pending, and provider-error outcomes and shall not imply that
  model-generated rationales establish factual correctness.

## 7. Known limitations and exclusions

- The Debate Archive UI is not connected to the debate retrieval API; its
  displayed rows are examples, not saved records.
- The enhanced debate analysis is a transcript summary and does not
  independently verify claims or fallacies.
- Findings content is static manuscript content; interactive results do not
  update it.
- The contact form is not operational.
- The shared PIN is a browser-page gate, not a security boundary for backend
  APIs.
- Model output quality, cost, latency, context limits, and availability depend
  on external providers.
- Generated questions are research candidates and require human review and
  experimental validation before conclusions about balance or quality.
