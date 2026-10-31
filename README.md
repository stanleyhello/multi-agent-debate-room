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

4. Open http://127.0.0.1:5173 and choose **Debate Room Demo**, or go directly to
   http://127.0.0.1:5173/debate-room. Restart the backend after changing its environment settings.

### Frontend SPA

The Vite entry point is `frontend/src/main.tsx`, which mounts `App.tsx`.
React Router renders the existing pages inside the shared navigation and
footer. The working debate UI lives in
`frontend/src/pages/DebateRoom-02-Eave.tsx`, at `/debate-room`.
The application is English-only, with static page content in
`frontend/src/content.json` and no translation framework or language selector.
`/` displays Home; the other pages use `/about`, `/enhanced-debate/configuration`,
`/debate-archive`, `/findings`, `/faq`, and `/contact`. Old `/en/...` and `/es/...` bookmarks
redirect to the corresponding English route, preserving query strings and hashes.
Old `/testimonials` links redirect to `/findings`.
Old `/services` links redirect to `/enhanced-debate/configuration`.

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
