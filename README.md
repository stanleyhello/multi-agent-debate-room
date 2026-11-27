# Multi-Agent Debate Room

Research platform and browser-based debate room for evaluating whether multi-agent LLM debate improves reasoning.

## Minimal local app

The app supports two opposing advocates and one judge, with selectable models
for each role. Enter a question, choose 1–20 rounds, and watch each completed
response appear. Configure the first speaker, custom prompts, and argument word
limit in the debate form. The judge runs after all debate turns. The word limit
is a prompt instruction, not a hard cutoff: responses are preserved in full even
if a model exceeds the requested length. The judge does not receive this
word-limit instruction. Provider context and quota limits still apply.
The original demo keeps results on its page; refreshing or leaving it resets
them. The enhanced workflow retains its run across its three steps, but refreshing
or leaving that workflow also resets it. Leaving either flow cancels its active
browser request.

1. Put your API key in `backend/.env` as `OPENAI_API_KEY=your_key`. A placeholder
   file is provided locally; for a fresh checkout, copy `backend/.env.example`
   to `backend/.env`. The real `.env` file is ignored by Git.
   Also configure `SITE_PIN` for the existing PIN page gate.
2. Install backend dependencies and start the API from the repository root:

   macOS / Linux:

   ```sh
   python3 -m venv .venv
   .venv/bin/python -m pip install -r backend/requirements.txt
   .venv/bin/uvicorn main:app --app-dir backend --env-file backend/.env --host 127.0.0.1 --port 8080
   ```

   Windows (Git Bash or PowerShell):

   ```sh
   python -m venv .venv
   ```

   Activate with `source .venv/Scripts/activate` in Git Bash or
   `.\.venv\Scripts\Activate.ps1` in PowerShell, then run:

   ```sh
   python -m pip install -r backend/requirements.txt
   python -m uvicorn main:app --app-dir backend --env-file backend/.env --host 127.0.0.1 --port 8080
   ```

   If already inside `backend` with the environment activated, use
   `python -m pip install -r requirements.txt` and
   `python -m uvicorn main:app --env-file .env --host 127.0.0.1 --port 8080`.

3. In a second terminal, start the frontend from the repository root:

   ```sh
   npm ci --prefix frontend
   npm run dev --prefix frontend
   ```

4. Open http://127.0.0.1:5173. Enter the site PIN if you have not signed in;
   otherwise your remembered login opens **Debate Configuration** directly.
   The standalone demo remains at http://127.0.0.1:5173/debate-room.
   Restart the backend after changing its environment settings.

### Frontend SPA

The Vite entry point is `frontend/src/main.tsx`, which mounts `App.tsx`.
React Router renders the existing pages inside the shared navigation and
footer. The working debate UI lives in
`frontend/src/pages/DebateRoom-02-Eave.tsx`, at `/debate-room`.
The application is English-only, with static page content in
`frontend/src/content.json` and no translation framework or language selector.
`/` redirects to `/login` without a remembered login, or to
`/enhanced-debate/configuration` after signing in. Other pages use `/about`, `/enhanced-debate/configuration`,
`/debate-archive`, `/components`, `/findings`, `/faq`, and `/contact`. Old `/en/...` and `/es/...` bookmarks
redirect to the corresponding English route, preserving query strings and hashes.
Old `/testimonials` links redirect to `/findings`.
Old `/services` links redirect to `/enhanced-debate/configuration`.

### 50/50 Test: Generated Question Evaluations

Open **50/50 Test** at `/components` after signing in. The reusable
`frontend/src/components/50-50qs.tsx` component is rendered by
`frontend/src/pages/50-50QuestionTest.tsx`. Customize the researcher guidance and
choose a category, enter **1–12,000** questions (default **8**), then select
**Generate Questions**. More than 8 can take minutes; large sets can take hours
and consume hundreds of paid calls. Keep the tab open. Progress updates after
each batch. **Cancel generation** stops further batches; an in-flight call may
still consume credits. Open **Generated debate questions** to browse the completed
set in pages of 25 and expand rows for the opposing positions and balance rationale.
Generating again replaces the displayed set only after every batch succeeds;
previous results and downloads remain available on failure.
Leaving or refreshing this page clears the generated in-memory set unless you have
prepared or started an evaluation with it.

The page reuses the MMLU evaluation controls and results workflow, but replaces the
MMLU dataset importer with the generator. Choose single-agent, debate, convergence,
or independent voting, along with models, prompts, answer format, sample size/seed,
temperature, output limit, and concurrency. New samples default to all generated
questions; a subject filter or smaller sample can select fewer. **Prepare sample
without running** freezes questions and settings without evaluation-model calls.
Question generation itself uses provider credits. **Start** and **Resume** use
evaluation-model credits.

Positions A/B become the two answer options. There is **no answer key or accuracy
score**: results report A/B selection counts and rates, invalid responses, valid
selection rates, convergence agreement, voting ties, tokens, and request time.
Selection percentages exclude invalid/error/pending answers; valid-selection rates
use the entire sample. Reuse a completed single-agent sample for multi-agent
comparisons of unchanged/changed selections. Agreement uses only pairs with valid
answers in both runs; changes do not mean improvements or regressions.

The `/question-evaluations` API provides prepare/start, saved runs, pause/resume,
comparison, and JSON/sample downloads. New requests include the complete generated
`question_set`; reuse requests instead include `source_run_id` and optionally
`source_limit`. Validated snapshots, generator metadata, settings, attempts, and
results are saved in the existing `EVALUATION_DATA_DIR` run/sample storage, not the
database. The generator's balance rationale is preserved for research but excluded
from model prompts. Saved 50/50 runs remain available after reload or regeneration
and are isolated from MMLU's `/evaluations` listings and operations. MMLU's answer
keys, scoring, defaults, and evaluation protocols are unchanged.

The backend's `POST /api/components/questions/generate` accepts:

```json
{"count": 8, "category": "mixed", "prompt": "Favor everyday tradeoffs."}
```

Each request generates one batch of 1–24 questions (default 8). For larger sets,
the browser requests batches sequentially, sending `previous_questions` (the
earlier question titles) with each continuation. It combines complete batches
under the first batch's set ID and assigns consecutive IDs across the set.
Category can be `mixed` (default) or one of the eight
category names shown in the UI; optional `prompt` is limited to 4,000 characters.
Researcher guidance cannot replace the backend's core generation instructions.
Mixed sets allocate questions as evenly as possible across the eight categories;
any remainder goes to categories in display order. A single-category set uses
that category for every question.

Generation uses the existing LiteLLM OpenAI integration with strict JSON-schema
output, then validates every field independently. Blank/malformed rows, identical
positions, and normalized duplicate titles are rejected across the set. Close
lexical paraphrases are checked within the batch and against the last 24 prior
titles, keeping the model prompt and fuzzy comparisons bounded. Up to three calls
per batch fill missing questions/category slots; incomplete batches return an
error, never mock questions or a partial success. Each call has a 90-second
deadline and each batch request a 240-second deadline. Provider
authentication, quota/rate-limit, timeout, and response errors are reported without
including provider credentials. Set any reverse-proxy timeout above 250 seconds;
the Cloud Run deployment now allows 300 seconds.

**Research limitation:** these are candidate balanced questions, not empirical proof
of equal argumentative strength. Prompt instructions and lexical deduplication do
not establish semantic uniqueness, factual soundness, or equal quality of opposing
arguments. Researchers must review candidates and validate balance experimentally
before interpreting stronger-vs-weaker model comparisons.

**Backend environment:**

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Required server-side OpenAI credential. |
| `QUESTION_GENERATOR_MODEL` | OpenAI model supporting structured JSON output; defaults to `OPENAI_MODEL`, then `gpt-6-luna`. |
| `SITE_PIN` | Existing shared site PIN used at login. |

Restart the API after changing configuration. Configure these values in the deployed
backend's secret/environment settings too: the deployment preserves service settings
but does not upload local secrets.
Never put provider keys or the site PIN in `VITE_*` variables.
The only frontend API setting remains `VITE_API_URL`.

The existing `/login` checks `SITE_PIN` and returns `{"status": "ok"}` on success.
The frontend stores its existing `authed` flag in local storage to control access
to pages, including 50/50 Test. This remembered login survives refreshes and server
restarts; successful PIN entry opens Debate Configuration. No signing key, session token, or authorization
header is required. This is a browser page gate, not server-side API authorization:
the generator endpoint is directly callable, like the existing debate endpoints.

CSV and JSON downloads use the displayed set, with no further API calls. JSON
preserves all metadata (`question_set_id`, UTC `generated_at`, configured `model`)
and all generated questions. CSV includes that metadata on every record and uses
UTF-8 with a BOM, quoted/escaped fields, and apostrophe prefixes for spreadsheet
formula-like cells; JSON retains the original strings.

**Run and test:** start the backend and frontend using the commands above, then
visit `/components`. Evaluation file locking uses `fcntl.flock` on Linux (including
Cloud Run) and a nonblocking `msvcrt` byte-range lock on Windows. Both reject
overlapping operations with HTTP 409 and release locks when their file handles
close. Locks coordinate processes sharing a filesystem, not separate Cloud Run
instances. No extra locking dependency is required. Focused tests run on Windows:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend -p test_question_generator.py -v
.\.venv\Scripts\python.exe -m unittest discover -s backend -p test_evaluation.py -v
.\.venv\Scripts\python.exe -m unittest discover -s backend -p test_balanced_evaluation.py -v
npm run build --prefix frontend
npm test --prefix frontend -- question-generator.spec.js balanced-evaluation.spec.js evaluation.spec.js connection.spec.js
```

On Linux, run the full backend suite with
`(cd backend && ../.venv/bin/python -m unittest -v)`.
All generator tests mock provider replies; they do not consume OpenAI quota or
claim to validate actual question balance. Browser tests cover navigation, loading,
expansion, regeneration, PIN page gating, responsive layout, and the downloaded files.

### Debate Archive

The **Debate Archive** navigation link opens `/debate-archive`, implemented in
`frontend/src/pages/DebateArchive.tsx`. This is a layout prototype with centered
headings, a bordered instruction panel, and nine explicitly labeled sample
name/date rows with cyan **Update** and **Delete** buttons. Both actions are
disabled; Update is intended to rename a debate only when implemented.
No archive storage or API is connected, and completed debates are not saved here.
The sample rows are static content, not actual debate records.

### Enhanced Debate Room

The **Enhanced Debate Room** navigation link starts a three-page workflow:

1. **Debate Configuration** (`/enhanced-debate/configuration`): set the same
   question, models, rounds, word limit, speaker order, and prompts as the demo.
   **Start Debate** sends one request to the existing `/debate` API and opens the room.
2. **Debate Room** (`/enhanced-debate/room`): stream responses, retry status,
   errors, and the judge verdict. Completed responses remain visible on failure.
   **Analyze the Debate** becomes available only after completion with a verdict.
3. **Debate Analysis** (`/enhanced-debate/analysis`): review the full transcript,
   judge verdict, response count, whitespace-based word counts, and reported
   token usage. This is a local summary, not a new AI call or a fact-check.
   Missing usage is shown as unavailable, never assumed to be zero.

State is kept in memory while this workflow is open. Moving between its steps
does not restart the request; starting another debate replaces the previous run.
Refreshing or navigating outside the workflow clears configuration and results.
Direct room/analysis links without a run return to configuration, and analysis
links before completion return to the room. No results are saved to Findings.
The original `/debate-room` demo remains independent. Both flows share the form,
streaming hook, model defaults, and transcript components.

Findings presents **Exploring Multi-Agent Debate**, an undergraduate manuscript
with author credits, an abstract placeholder, Introduction, Materials and Methods,
Results, Discussion, and an annotated bibliography. Section links, a reporting-status
table, and a responsive reading layout support manuscript navigation. Its content
lives under `findings` in `frontend/src/content.json`. The evaluation protocol is
proposed, the hypotheses are untested, and no aggregate dataset is connected.
Interactive debates do not update the manuscript automatically. Real-time fact
checking and systematic fallacy verification remain research objectives, not
validated capabilities or measured findings.

The debate page retains model selection, rounds, word limit, first speaker,
custom prompts, streamed responses, provider badges, error reporting, and the
judge verdict. The Contact navigation link is commented out. The `/contact`
route remains accessible directly, but its form is explicitly disabled until
Firebase is configured and submission is implemented.

All page content shares the Debate Room's compact layout and muted palette
through `frontend/src/style.css`, imported once by `main.tsx`. The `.app-page`
wrapper scopes the shared typography, forms, buttons, badges, and panels.
Informational pages use semantic HTML instead of Bootstrap page components;
FAQ uses native expandable details to explain the research purpose, free access,
debate configuration, judge verdicts, analysis, and current limitations. Its primary
action opens the Enhanced Debate Room configuration. Navigation and the footer retain their
existing Bootstrap styling. `main.tsx` imports Bootstrap's compiled CSS before
`style.css`, which preserves the custom Bootstrap palette and global body font.
No Sass compilation is required.

Production hosting must rewrite frontend routes to `index.html` so direct links
and refreshes work. The existing Firebase Hosting SPA rewrite supports this.
`npm run build --prefix frontend` runs TypeScript checking before bundling.

The API retries rate-limited turns twice, preserving completed contributions on
failure. It never runs the judge on an incomplete debate. Tests use simulated
model replies and do not consume OpenAI quota:

```sh
.venv/bin/python -m pip install -r backend/requirements-dev.txt
(cd backend && ../.venv/bin/python -m unittest -v)
npm run build --prefix frontend
npm test --prefix frontend
```

On Windows, with the virtual environment activated, run the Python checks from
the repository root using:

```sh
python -m pip install -r backend/requirements-dev.txt
python -m unittest discover -s backend -v
```

This version is intended for local use. Cloud deployment and configuring a cloud
OpenAI secret are separate steps; the existing deployment workflow does not upload
your local `.env` file.

## Project management

Use the [GitHub Project](https://github.com/users/stanleyhello/projects/3) to claim and track work. It includes a Task Board and a Master Tasklist table. Issues have target week numbers and completion criteria. New repository issues are automatically added to the project.

- Assign yourself to a task before starting and agree on a teammate reviewer.
- Move tasks through Todo, In Progress, and Done.
- Refine later-week tasks during weekly planning.
- Week numbers are relative; the team will set calendar dates.
- Stretch goals are optional.
- Work on feature branches and use pull requests with teammate review.

## Eight-week plan

### Week 1 — Project scope and research

- Define the minimum viable research platform and consumer product
- Review debate systems and reasoning research
- Define the research question and success metrics
- Select initial evaluation areas
- Research model access and development costs
- Choose the initial stack and system architecture
- Prioritize required features, experiments, and stretch goals

### Week 2 — Infrastructure and data design

- Set up the repository and project workflow
- Configure branch protection, PR reviews, and automated tests
- Set up GCP access, billing alerts, and secret management
- Set up Firebase frontend hosting
- Deploy a basic FastAPI service to Cloud Run
- Set up Cloud SQL and choose the data format
- Design debate and experiment storage
- Verify frontend, backend, and database connectivity
- Document local setup and deployment

### Week 3 — Core debate engine

- Integrate the OpenAI API
- Integrate the Anthropic API
- Define the initial debate format
- Draft debater and judge prompts
- Build debate orchestration
- Expose core debate configuration
- Save transcripts, settings, and judgments
- Build a basic research testing interface
- Handle failures and incomplete runs

### Week 4 — Research interface and experiment preparation

- Compare prompts and select versioned defaults
- Expose supported research settings in the interface
- Build a batch experiment runner
- Export experiment results
- Test debate flow and persistence
- Select pilot questions and evaluation metrics
- Implement the single-agent baseline
- Define ties, abstentions, and judge policies
- Prioritize experiment variables

### Week 5 — Pilot experiments and fact-checking

- Run pilot variable comparisons
- Check pilot results and fix defects
- Select and prepare a fact-checking dataset
- Implement opposing true/false debate and judge evidence rules
- Score fact-checking and compare with the baseline
- Validate the main experiment protocol

### Week 6 — Main experiments and forecasting

- Run the main variable and fact-checking experiments
- Analyze accuracy, consistency, bias, latency, and cost
- Research and design the forecasting pilot
- Run a forecasting pilot and single-agent comparison
- Document findings and follow-up needs

### Week 7 — Consumer interface and debate archive

- Define consumer use cases and wireframes
- Build the polished consumer debate interface
- Build the debate archive interface
- Add progress and error states; test usability

### Week 8 — Final analysis and delivery

- Complete essential follow-up experiments
- Prepare final analysis, charts, and limitations
- Complete final integration testing and priority fixes
- Finalize setup, user, and reproduction documentation
- Prepare the presentation, demo, and course submission

## Experiment variables

Number of rounds, argument length, debater model and prompt, thinking effort, judge model and prompt, internet search, first-turn order, and variation between identical runs.

Compare with single-agent performance on the same questions using comparable information and resource budgets. Distinguish persuasive win rate from accuracy. Document evidence access and historical-outcome leakage limitations in forecasting.

## Planned stack

- Frontend hosting: Firebase
- Python services: FastAPI on Cloud Run
- Database: Cloud SQL (engine and JSON/JSONB schema to be confirmed)
- Initial model APIs: OpenAI and Anthropic

These are planning choices, not an implemented application.

## Security and setup

Never commit API keys or credentials. Use local environment files and managed deployment secrets. Local setup, deployment instructions, automated tests, and branch protection are tracked in Week 2.



## Local MMLU-Pro evaluations

The **Evaluation format** selector offers Single agent, Debate, Convergence, and
**Voting**. Voting uses 1–20 independent instances of the selected model (default
3). Each receives the same zero-shot single-agent prompt, with the same output
format, temperature, and token limit, and never sees another voter's answer.
The option with the most valid votes wins; a strict majority is not required.
Ties, including ties among three or more options, are resolved using a saved,
versioned random rule derived from the sample seed, dataset revision, question ID,
and sorted tied options. Identical vote totals and settings reproduce the tie
decision across runs and resumes; model responses themselves may vary.

Invalid responses are excluded from the tally. With no valid votes, the question
is invalid and counts as wrong. Provider errors stop the run for resume; already
saved votes (including invalid votes) are preserved. Voters run sequentially per
question, so batch size still bounds simultaneous provider requests. A run makes
`questions × agents` calls before retries. Temperature 0 may yield identical votes.
Results show individual responses, valid voter counts, tallies, and tie decisions,
and include those records in the JSON export. Reusing a completed single-agent
sample automatically links the usual paired baseline comparison.

New evaluations use shared instruction version `mmlu-shared-v1`. Single-agent,
every voter, debate A's opening, and both convergence openings receive identical
instructions and question context, without role names, round labels, or empty
transcripts. Other turns receive the common solving/answer-format instructions
plus their configured role, disagreement, or locked-answer instructions. Opening
solver prompts are fixed; custom role prompts apply to the remaining turns.
Text answers use the same `mmlu-final-answer-v2` parser and normal-completion
requirement everywhere. Structured answers share the JSON parser, with narrower
allowed-choice enums for assigned debate positions. Debate role constraints are
additional protocol checks, not alternate answer parsers.

New prompt versions are single `mmlu-pro-zero-shot-v3`, voting `mmlu-pro-voting-v2`,
debate `mmlu-pro-debate-v4`, and convergence `mmlu-pro-convergence-v3`; structured
variants append `-structured`. Historical results, prepared runs, and interrupted
runs keep their saved protocol when resumed. Create new runs to compare the shared
version; use identical model/settings and question snapshots across conditions.

Open **MMLU Evaluation** from the navigation bar (`/mmlu-evaluation`). Install the updated backend
dependencies and use the normal backend/frontend startup commands above. Set the
API key for the selected provider in this checkout's `backend/.env`:
`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or `OPENROUTER_API_KEY`. Worktrees do not copy
ignored environment files from other checkouts.

For this local setup, use Python 3.11 to create `.venv`. The initial Python 3.14
environment logged fatal SSL transport errors during a concurrent evaluation;
the local server now uses Python 3.11 as a workaround. Provider timeout and
connection failures are saved with diagnostic exception types and HTTP status
where available, without exception bodies or credentials. Failed questions can
be retried by resuming the same run; completed answers are preserved.

**Qwen3.7 Flash (OpenRouter)** is available for both evaluations and debate roles.
It uses the LiteLLM identifier `openrouter/qwen/qwen3.7-flash` and reads
`OPENROUTER_API_KEY` from the local environment. Select it in the model dropdown;
evaluation temperature and maximum output tokens apply as usual. It is the default
model in the evaluation form and requires no OpenAI API key. Restart the backend
after editing `backend/.env`.

**GPT-6 Luna and GPT-6 Sol (OpenAI)** accept only temperature 1. Evaluation runs
(MMLU and 50/50) that call either model, as an evaluator, debater, or judge, must
use **Temperature 1**, which then applies to every model in the run. The form
warns and the API rejects other values before saving or resuming a run.
Collaboration Convergence never calls its judge, so its judge model is exempt.
These models also reject `max_tokens`, so the backend sends the maximum output
tokens as `max_completion_tokens`.

1. Click **Import MMLU-Pro**. The backend downloads the official
   [TIGER-Lab/MMLU-Pro](https://huggingface.co/datasets/TIGER-Lab/MMLU-Pro) dataset,
   resolves its current commit, and loads both splits at that pinned revision.
   Subsequent imports reuse this cached version. No model calls happen during import.
2. Select a model, subject (or all subjects), question count, seed, temperature,
   and maximum output tokens. The default baseline samples 500 test questions with
   seed 42, uniformly without replacement from the selected pool. This does not
   guarantee every subject is represented.
   New runs default to 16,384 output tokens (including internal reasoning) and a
   600-second timeout per provider request. Existing runs retain their saved
   settings when resumed. Batch size defaults to **5 concurrent questions**
   (configurable from 1–20). As a question finishes, the next starts; results are
   saved individually. Older runs without this setting retain concurrency 1.
   **Answer format** offers the existing text protocol or **Structured · answer
   and explanation**. Structured mode requests a strict JSON schema with one
   answer letter and an explanation, validates the JSON locally, and displays
   the explanation normally. Raw JSON, parsed fields, exact schema, and routing
   settings are retained in saved attempts. It uses separate prompt/parser
   versions and does not rescore historical runs. A truncated response remains
   invalid even if it contains an early answer field. Llama structured runs are
   pinned to CoreWeave, whose endpoint advertises `structured_outputs`; automatic
   provider fallback is disabled for that condition. Other OpenRouter models
   require endpoints accepting the requested schema parameters and still undergo
   local validation. Unsupported settings produce an error, not a silent switch
   back to text. The same format choice applies to single-agent, debate, and
   convergence, preserving independent openings, locked advocate choices, and
   the judge's ability to choose any original option. Schema constraints and
   field ordering can affect accuracy; treat this as a distinct experiment.
3. Choose **Prepare sample without running** to save the question set and settings
   without making model requests. Then choose **Start prepared evaluation** when
   ready, or use **Start single-agent test** to prepare and start in one action.
   Starting uses the configured provider's API
   credits. Each question is an independent **zero-shot** model call: only
   instructions, the subject, question, and answer options. No solved examples
   are included, and validation questions are not used. The test answer key and
   explanation never enter the prompt. Placeholder `N/A` options are removed;
   answer indices are remapped and checked before scoring.
4. Watch progress and expand individual answers. **Pause after active questions**
   stops scheduling new questions and lets active requests finish and save. An
   unrecoverable request error also stops scheduling while active requests finish.
   Rate-limit retries honor the provider's `Retry-After` header when present.
   Reloading or closing the
   browser does not stop a run while the backend stays running. After a backend
   interruption, choose the saved evaluation and **Resume unfinished questions**.
   Completed and invalid responses are not requested again; API errors are retried.
5. Download JSON results, including the sample IDs, dataset revision, sample hash,
   exact prompts, requested/reported model, provider response IDs,
   generation settings, token usage, latency, raw responses, and attempt history.
   The sample seed controls question selection, not provider determinism. Reuse
   the same revision, subject selection, count and seed for a matching sample.

Accuracy is correct answers divided by answered questions, with invalid or
truncated responses counted as wrong. API errors and pending questions are
reported separately and excluded from accuracy. Each subject uses the same
definition; overall accuracy weights each question equally. Tokens sum reported
usage across saved attempts; failed provider requests may have unreported usage.
Unparseable responses are never replaced with random guesses. This **zero-shot**
pilot differs from the official five-example evaluation and is not a direct
leaderboard reproduction. A 50-question result is preliminary. The results also
show a 95% Wilson accuracy interval and a count of truncated outputs. The interval
is an approximate sampling-uncertainty summary, not a guarantee of model quality;
it excludes unanswered/API-error questions and is provisional during a run.

Each newly prepared run stores a fixed sample under
`backend/evaluation_data/samples/{sample_id}.json`. Sample identity includes the
dataset revision, full question snapshots, and question order. Use **Question
sample** or **Use these questions for another run** to copy an existing sample
exactly into a fresh run with independent results and new model settings. This
works without reloading or resampling the current dataset. Download the question
sample for a manifest containing question IDs, text, and options (no answer keys).
Full answer keys remain in the backend's local snapshots for scoring. This sample
can later be reused by the debate evaluator. Results are paginated in groups of 25.

### MMLU debate evaluation

Select **Debate** under **Evaluation format**. Choose your completed single-agent
run in **Question sample** to attach its exact question snapshots and baseline
results. **Sample scope** offers the full saved sample or its first 10 questions
as a pilot. The pilot is a new immutable subset; it does not modify the baseline.
Comparison uses only the matching subset when running a pilot.

The existing Debate Room and MMLU evaluation share `backend/debate_engine.py`:
turn scheduling, role model selection, round/word-limit instructions, provider
retries (including `Retry-After`), and sequencing the judge after the debaters.
They also share `DebateSettings` and the frontend `DebateControls` component for
models, rounds, word limit, speaking order, and expandable custom prompts.
Free-form debates retain their original advocate/winner-judge prompts; the MMLU
protocol wraps that engine with multiple-choice context and validation.

The versioned `mmlu-pro-debate-v2` protocol works as follows:

1. Agent A sees the question and all valid options and selects an answer with an
   opening argument. Agent B sees only A's chosen letter, not its reasoning, and
   selects another valid original option with its own opening argument.
2. Those openings are round 1. Each subsequent round gives both agents the
   completed transcript so far. Both must retain their assigned answers.
   **First Speaker** controls rebuttal order; initial selection always runs A then B.
3. The judge sees the question, all options, and the valid completed debate.
   It selects the correct answer from any original option, including choices
   neither advocate selected. Its task is answer correctness, not a speaker win.
4. The backend scores that final answer against the hidden key. Neither baseline
   responses, baseline correctness, dataset explanations nor answer keys are
   included in any participant's prompt. No worked examples or search are used.

Defaults: Qwen3.7 Flash for all three roles, 2 rounds, no word limit,
16,384 output tokens and a 600-second timeout per call, and 5 concurrent
debates. A 2-round debate requires 5 calls per question before retries: 2 openings,
2 rebuttals and a judgment. Each active debate sends at most one provider request
at a time. Each call has a fresh output budget covering internal reasoning plus
visible output. Transcript history is input and does not subtract from that
output budget; input and output together must fit the model's context window.
The original free-form Debate Room retains its optional word-limit control.
Previously executed v1 debate runs retain their saved word caps and prompt version
when resumed; new MMLU runs use v2 without a word cap.

**Prepare sample without running** does not call a model. Starting a prepared
debate uses API credits. The baseline run is never overwritten. Every completed
turn and provider attempt is saved, with the exact prompts, raw visible output,
selected answer, model identity, settings, usage, latency and finish reason.
Resuming a provider failure skips previously completed turns. Empty, truncated,
malformed, same-answer B selections or switched answers invalidate the question;
the judge is not called on an incomplete debate. These invalid questions are
terminal and count as wrong. Provider/network errors remain resumable and are
reported separately. Pause stops new questions and lets active debates finish;
a server interruption retains completed turns for the next resume. An in-flight
request whose outcome is unknown may be repeated after an interruption.

The comparison panel links the saved baseline by ID and checks exact question
snapshots and dataset revision. It reports accuracy over all selected questions,
wrong-to-correct and correct-to-wrong transitions, valid-answer rates, recorded
tokens and summed request time. While questions or request errors remain, the
comparison is provisional. Per-question details show the baseline response,
assigned answers, full debate and judge output. Exports include the transcripts,
per-attempt metadata and comparison. Independent-answer voting and database-backed
job scheduling are not part of this version.

### Convergence evaluation

Choose **Convergence** under **Evaluation format**. This uses the same saved
samples, role models, rounds, prompts, token limits, retries, checkpoints and
baseline comparison as Debate. The `mmlu-pro-convergence-v1` protocol changes
the initial answer-selection step: both agents receive only the question and
options, independently. B does not see A's answer or argument, and is free to
agree. These first two requests execute sequentially within a question but
share no answer information.

If the two valid answers match, the shared answer is final. No rebuttals or judge
are called, even if the agreed answer is wrong against the hidden key. If they
disagree, their responses become round 1 of the normal debate. Remaining rounds
retain the agents' assigned answers, and the judge selects from all original
options. With the default 2 rounds, agreement uses 2 calls and disagreement uses
5 calls before retries. There is no word limit.

Results show initial agreement/disagreement counts and completed judgments, plus
the resolution path for each question. Both initial choices must be valid and
complete; malformed or truncated responses do not count as agreement. Saved
initial answers and agreement checkpoints are reused on resume without repeating
completed calls. The answer key remains hidden and is used only for scoring.

### Judge-prompt experiments on fixed debates

`scripts/run_judge_prompt_experiment.py --source-run RUN_ID` prepares and runs
three frozen alternative judge prompts plus a repeat of the source judge prompt.
The source must be a completed debate run with valid turns on every question.
All existing debater turns and exact question prompts are reused as checkpoints;
only the judgment is regenerated through the shared debate engine. Variants run
sequentially, with at most five concurrent judge requests in each variant. Model,
temperature, output budget and official answer keys are unchanged.

Experiment manifests are saved under `backend/evaluation_data/judge_experiments/`.
Each variant is a separate saved evaluation, labeled **Judge trial** in the app.
Its attempts, tokens and latency cover new judging only, not the reused debater
work. Original runs are preserved. Resume an interrupted experiment using
`--experiment-id EXPERIMENT_ID`; completed variants are skipped. The final report
contains official accuracy, paired improvements/regressions, token usage, reported
costs and full judge prompts. These are prompt-development trials, not held-out
evidence that selecting the best-performing prompt will improve future questions.

Data and run snapshots are written atomically under `backend/evaluation_data/`
(ignored by Git). Set `EVALUATION_DATA_DIR` to an absolute directory to store
them elsewhere. This is local persistent storage: use a persistent disk if
running on a server. Cloud Run's ephemeral filesystem does not preserve these
files across instance replacement, and this feature is not a distributed job
queue. File locks prevent two processes sharing this directory from executing
the same run simultaneously. A crash during an in-flight provider request can
leave its outcome unknown; resuming may repeat that unfinished request.

The backend exposes `/evaluations/dataset` (status/import), `/evaluations`
(list/create), `/evaluations/prepare` (save without running), and
`/evaluations/{id}` (detail), with `/pause`, `/resume`, `/sample`, and
`/export` actions. The frontend polls saved progress; the batch runs independently
of the browser. Database integration is deferred.

## Project management

Use the [GitHub Project](https://github.com/users/stanleyhello/projects/3) to claim and track work. It includes a Task Board and a Master Tasklist table. Issues have target week numbers and completion criteria. New repository issues are automatically added to the project.

- Assign yourself to a task before starting and agree on a teammate reviewer.
- Move tasks through Todo, In Progress, and Done.
- Refine later-week tasks during weekly planning.
- Week numbers are relative; the team will set calendar dates.
- Stretch goals are optional.
- Work on feature branches and use pull requests with teammate review.

## Eight-week plan

### Week 1 — Project scope and research

- Define the minimum viable research platform and consumer product
- Review debate systems and reasoning research
- Define the research question and success metrics
- Select initial evaluation areas
- Research model access and development costs
- Choose the initial stack and system architecture
- Prioritize required features, experiments, and stretch goals

### Week 2 — Infrastructure and data design

- Set up the repository and project workflow
- Configure branch protection, PR reviews, and automated tests
- Set up GCP access, billing alerts, and secret management
- Set up Firebase frontend hosting
- Deploy a basic FastAPI service to Cloud Run
- Set up Cloud SQL and choose the data format
- Design debate and experiment storage
- Verify frontend, backend, and database connectivity
- Document local setup and deployment

### Week 3 — Core debate engine

- Integrate the OpenAI API
- Integrate the Anthropic API
- Define the initial debate format
- Draft debater and judge prompts
- Build debate orchestration
- Expose core debate configuration
- Save transcripts, settings, and judgments
- Build a basic research testing interface
- Handle failures and incomplete runs

### Week 4 — Research interface and experiment preparation

- Compare prompts and select versioned defaults
- Expose supported research settings in the interface
- Build a batch experiment runner
- Export experiment results
- Test debate flow and persistence
- Select pilot questions and evaluation metrics
- Implement the single-agent baseline
- Define ties, abstentions, and judge policies
- Prioritize experiment variables

### Week 5 — Pilot experiments and fact-checking

- Run pilot variable comparisons
- Check pilot results and fix defects
- Select and prepare a fact-checking dataset
- Implement opposing true/false debate and judge evidence rules
- Score fact-checking and compare with the baseline
- Validate the main experiment protocol

### Week 6 — Main experiments and forecasting

- Run the main variable and fact-checking experiments
- Analyze accuracy, consistency, bias, latency, and cost
- Research and design the forecasting pilot
- Run a forecasting pilot and single-agent comparison
- Document findings and follow-up needs

### Week 7 — Consumer interface and debate archive

- Define consumer use cases and wireframes
- Build the polished consumer debate interface
- Build the debate archive interface
- Add progress and error states; test usability

### Week 8 — Final analysis and delivery

- Complete essential follow-up experiments
- Prepare final analysis, charts, and limitations
- Complete final integration testing and priority fixes
- Finalize setup, user, and reproduction documentation
- Prepare the presentation, demo, and course submission

## Experiment variables

Number of rounds, argument length, debater model and prompt, thinking effort, judge model and prompt, internet search, first-turn order, and variation between identical runs.

Compare with single-agent performance on the same questions using comparable information and resource budgets. Distinguish persuasive win rate from accuracy. Document evidence access and historical-outcome leakage limitations in forecasting.

## Planned stack

- Frontend hosting: Firebase
- Python services: FastAPI on Cloud Run
- Database: Cloud SQL (engine and JSON/JSONB schema to be confirmed)
- Initial model APIs: OpenAI and Anthropic

These are planning choices, not an implemented application.

## Security and setup

Never commit API keys or credentials. Use local environment files and managed deployment secrets. Local setup, deployment instructions, automated tests, and branch protection are tracked in Week 2.

### Historical forecasting experiments

The dedicated `/forecasting-evaluation` page is a minimal BTF-3 single-agent pilot.
It reuses MMLU styles and supports seeded question sampling, preview, explicit
start, saved results and Brier scores. See [local setup and protocol](docs/forecasting-experiments.md).
