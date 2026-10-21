# Multi-Agent Debate Room

Research platform and browser-based debate room for evaluating whether multi-agent LLM debate improves reasoning.

## Minimal local app

The app now supports two opposing advocates and one judge using OpenAI's
`gpt-6-luna`. Enter a question, choose 1–20 rounds, and watch each completed
response appear. The judge runs after all debate turns. Each debater argument is
requested to stay within 500 words through its prompt. Change `ARGUMENT_WORD_LIMIT`
at the top of `backend/main.py` and restart the backend to adjust it. Responses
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
