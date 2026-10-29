# Multi-Agent Debate Room

Research platform and browser-based debate room for evaluating whether multi-agent LLM debate improves reasoning.

## Minimal local app

The app now supports two opposing advocates and one judge using OpenAI's
`gpt-6-luna`. Enter a question, choose 1–20 rounds, and watch each completed
response appear. The judge runs after all debate turns. Each debater argument is
requested to stay within the configured word limit through its prompt. Use the
shared **Word Limit** control to adjust it (default 300 words). Responses
are preserved in full, even if the model exceeds the requested length. The judge
does not receive this word-limit instruction. OpenAI's context and quota limits still apply.
Results stay in the current page and disappear when it reloads.

1. Put your API key in `backend/.env` as `OPENAI_API_KEY=your_key`. A placeholder
   file is provided locally; for a fresh checkout, copy `backend/.env.example`
   to `backend/.env`. The real `.env` file is ignored by Git.
2. Install backend dependencies and start the API from the repository root:

   ```sh
   python3 -m venv .venv
   .venv/bin/python -m pip install -r backend/requirements.txt
   .venv/bin/uvicorn main:app --app-dir backend --env-file backend/.env --host 127.0.0.1 --port 8080
   ```

3. In a second terminal, start the frontend from the repository root:

   ```sh
   npm ci --prefix frontend
   npm run dev --prefix frontend
   ```

4. Open http://127.0.0.1:5173. Restart the backend after changing the key or model.

The API retries rate-limited turns twice, preserving completed contributions on
failure. It never runs the judge on an incomplete debate. Tests use simulated
model replies and do not consume OpenAI quota:

```sh
.venv/bin/python -m pip install -r backend/requirements-dev.txt
(cd backend && ../.venv/bin/python -m unittest -v)
npm run build --prefix frontend
npm test --prefix frontend
```

This version is intended for local use. Cloud deployment and configuring a cloud
OpenAI secret are separate steps; the existing deployment workflow does not upload
your local `.env` file.

## Local MMLU-Pro single-agent evaluations

Open **MMLU Evaluation** beside the Debate tab. Install the updated backend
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
