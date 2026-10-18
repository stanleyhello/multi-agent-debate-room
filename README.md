# Multi-Agent Debate Room

Research platform and browser-based debate room for evaluating whether multi-agent LLM debate improves reasoning.

## Debate Orchestrator microservice

The initial [Debate Orchestrator](midtier/ms_debate_orch/README.md) provides
FastAPI health and chat endpoints backed by Llama 3.3 MaaS through the Google
Cloud AI Platform SDK. See its README for local setup, API usage, and tests.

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
