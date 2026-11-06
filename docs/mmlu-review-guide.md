# PR #96 review guide

This feature adds MMLU evaluation at `/mmlu-evaluation` within the current SPA.
`frontend/src/main.tsx` still mounts `App.tsx`; `App.tsx` owns routing and the
existing layout/login wrapper. The standard and enhanced debate pages remain
separate routes. Evaluation styles are scoped under `.mmlu-page`.

The branch incorporates main's SPA and persistence/archive changes. Keeping the
existing PR preserves its discussion and commit history; reopening it is not
needed to use the current application structure.

## Suggested review order

1. **SPA entry and controls:** `frontend/src/App.tsx`,
   `frontend/src/components/Navigation.tsx`, `frontend/src/Evaluation.jsx`,
   `frontend/src/DebateControls.jsx`, and `frontend/src/mmlu.css`.
2. **Prompt and output contracts:** `backend/providers.py`,
   `backend/answer_format.py`, and `docs/mmlu-shared-protocol.md`.
3. **Shared orchestration:** `backend/debate_engine.py` and the adapter in
   `backend/main.py`. Ordinary debates and MMLU debates use the same turn loop;
   protocols supply their different instructions and answer constraints.
4. **Evaluation lifecycle:** `backend/evaluation.py`. Read ingestion and sample
   creation first, then single/voting/debate requests, execution and API routes.
   `backend/judge_experiments.py` is an optional judge-prompt research utility.
5. **Packaging and validation:** Docker/workflow changes, backend regression
   tests, and the three evaluation browser test files described below.

## Test orientation

- `backend/test_evaluation.py`: dataset normalization, deterministic samples,
  persistence/resume, scoring, voting and API behavior with fake model calls.
- `backend/test_mmlu_debate.py`: debate/convergence protocols, shared prompts and
  parsing, hidden-key isolation and checkpoint behavior with fake model calls.
- `frontend/tests/evaluation.spec.js`: Evaluation page import, sample setup,
  single-agent/voting results, resume and error states.
- `frontend/tests/mmlu-debate.spec.js`: shared controls, baseline reuse and debate
  transcript/comparison presentation.
- `frontend/tests/convergence.spec.js`: convergence settings and agreement/judged
  result presentation. Browser tests mock evaluation APIs, so they validate the
  frontend contract rather than model reasoning or a live database.

Run backend tests from `backend` with `LITELLM_LOCAL_MODEL_COST_MAP=true python -m
unittest discover`. From `frontend`, run `npm run build`, then `npx playwright test
tests/evaluation.spec.js tests/mmlu-debate.spec.js tests/convergence.spec.js`.

## Scope and review size

This PR is larger than the suggested 100–300-line review size. A guide does not
make it meet that target. It contains an accumulated research feature spanning
inference, API and UI contracts; splitting it now would require separately
reviewable dependent PRs. If that size is an assignment requirement, agree on
that split with the reviewer before merging. Future changes should separate
protocol changes, storage changes and UI changes into smaller scoped PRs.

## Storage boundary

MMLU data and checkpoints currently use local JSON under
`backend/evaluation_data` (or the configured data directory). The free-form
Debate Room's existing Cloud SQL persistence remains separate. Cloud database
migration for MMLU is a follow-up described in `docs/cloud-storage-migration.md`.
