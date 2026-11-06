# BTF-3 forecasting pilot

The `/forecasting-evaluation` page is a minimal single-agent research tool. It
uses MMLU's styles, the existing provider interface, and evaluation storage
helpers. User-authorized local pilots are recorded below; no deployment has been made.

## Local handoff

- Worktree: `/private/tmp/forecasting-experiments`, branch `codex/forecasting-experiments`.
- Page: http://127.0.0.1:5173/forecasting-evaluation
- Defaults: 20 questions, seed 42, `openrouter/openai/gpt-oss-20b`, temperature 0,
  maximum 4096 output tokens, low reasoning effort.
- **Prepare pilot** saves the exact questions and settings without model calls.
- Expand a question to inspect its criteria and historical background.
- **Start pilot** makes one paid OpenRouter request per question. Default: 20
  sequential calls, at most 81,920 requested output tokens total. Actual cost
  depends on provider pricing and usage; no fixed dollar estimate is guaranteed.
- Keep the backend running. Saved runs can be reopened; interrupted/failed calls
  require explicit **Resume / retry failed calls** and may incur another charge.
  Valid and invalid completed outputs are not automatically rerun or repaired.
- Same count and seed against this pinned revision produce the same manifest.
  Defaults are a pilot, not a held-out final evaluation set.

## Data and prompt boundary

[FutureSearch BTF-3](https://huggingface.co/datasets/futuresearch-ai/BTF-3),
revision `9778c11d33939ee0e3b05d249abcf51119f06244`, **CC-BY-NC-4.0**.
Loaded all **1,471 binary questions** (472 Yes, 999 No). Numeric questions and
scraped-page metadata are excluded. Dataset files and results are gitignored
under `backend/forecasting_data/`; no redistribution is part of this change.

Protocol `btf3-binary-background-v1` supplies only the question, criteria,
historical background, forecast date, horizon, evidence condition and item ID/hash.
Resolution, resolution explanation, reference probabilities and reference
rationales never enter model prompts. Scoring keys are in a separate file.
The source parquet is preserved for provenance but is never passed to the runner.
Source timestamps are preserved verbatim; `present_date` has no timezone label.

This is an exploratory, supplied-background pastcasting condition. It trusts
publisher historical annotations; individual evidence and outcome-determination
dates have not been independently audited. Original GPT-oss weights predate the
questions, but the checkpoint served through OpenRouter has not been independently
verified. Original GPT-oss-20b pilots used automatic provider routing. No browsing or retrieval is configured. This is not
a claim of guaranteed contamination freedom or full BTF leaderboard reproduction.
Qwen3.7 Flash is not offered because its release postdates these forecast dates.
The page also supports GPT-oss-120b (medium effort by default, Groq) and
Qwen3-30B-A3B-Instruct-2507 (no reasoning-effort parameter, Nebius FP8).
New-model runs pin those providers with fallbacks disabled and parameter support
required. Pinning a provider does not independently verify its serving checkpoint.
Model release provenance and provider routing are saved and hashed with each run;
the original question manifest remains unchanged across all three models.
The new model defaults allow 30,000 output tokens, including any thinking.
Original saved runs retain their settings and remain readable/resumable.

Primary score is mean `(probability - outcome)^2` over valid completed answers.
Lower is better; a constant 0.5 scores 0.25. Failures are visible and excluded
from that mean, with completion rate beside the score. Scores from 20 questions
are exploratory. Runs save inputs, settings, model metadata, responses, token
usage, latency and reported costs; missing costs remain explicit. Scoring prefers OpenRouter-reported
provider costs over LiteLLM estimates when available, including for older runs.

## Reloading data and starting the backend

From `backend`, using the project's Python environment and dependencies:

```sh
python -m btf3
FORECASTING_ALLOW_PAID=1 uvicorn main:app --host 127.0.0.1 --port 8080 --env-file .env
```

Provide `OPENROUTER_API_KEY` through the backend environment or a private `.env`;
never commit credentials. The dataset loader downloads the pinned parquet and
card and makes no model calls. Set `FORECASTING_DATA_DIR` to change local storage.
The default live execution gate remains off unless explicitly set. For this
local handoff it is enabled so the user can start their pilot from the page.

From `frontend`, run `npm run dev`. Background tasks and filesystem checkpoints
are local only; this is not durable Cloud Run execution. Existing MMLU artifacts
and unrelated dirty worktrees were preserved.

The earlier ForecastBench adapter, manual review CLI and ensemble runner remain
backend-only experiments. Their no-evidence protocol is separate; the page no
longer exposes demo/import/ensemble/comparison workflows. Additional interaction
methods and final evaluation design remain undecided.

## Verification

Offline tests cover source normalization, prompt leakage boundaries, sample
reproducibility, manifest integrity, probability validation, scoring, mocked
execution/resume and the explicit prepare/start UI boundary. No real provider
calls are used in verification.

## Initial model pilots — November 6, 2026

All three rows use the same 20 questions, seed 42, temperature 0, fixed background,
30,000-token ceiling and manifest
`c1bcaac5ced24bdac317189f1a99b7d8f6908451c16a3f05a6d33537e51530f8`.
Each run produced 20 valid forecasts with no automatic retries.

| Model | Effort | Provider | Brier | Reported cost (USD) | Sum of call time |
| --- | --- | --- | --- | --- | --- |
| GPT-oss-20b (existing user pilot) | medium | Groq 16 / DeepInfra 4 | 0.234335 | 0.007626505 | 44.025 s |
| Qwen3-30B-A3B-Instruct-2507 | none | Nebius FP8, pinned | 0.259390 | 0.004036 | 56.343 s |
| GPT-oss-120b | medium | Groq, pinned | 0.225995 | 0.009228 | 25.858 s |

New local run IDs: Qwen `5df03b88cf36412c905cb076f673c5b6`,
GPT-oss-120b `970d614fb15d4cde877ab04bf114a800`.
Baseline: `d16f09e0a4de4b4b814b1b210c9a2362`.
The 40 newly authorized calls cost $0.013264 in provider-reported usage.
Dataset rows, responses and local run files are excluded from Git.

The 120b improvement over the 20b medium baseline was 0.00834 Brier; its
95% paired bootstrap interval was [-0.05232, 0.074025]. Qwen's improvement was
-0.025055, interval [-0.10345, 0.054675]. Intervals use 2,000 replicates, seed 42.
Neither interval establishes an advantage on this small pilot. Provider differences
and possible relationships between questions limit interpretation. These are
setup/pilot results; settings should be fixed before a separate held-out evaluation.

The user requested cancellation of their high-effort 32,000-token run
`a5dcfd56127048198d94309775665f04`. Its five valid and six invalid results were
preserved; the twelfth request was interrupted with final usage unknown.
Cancelled runs cannot be resumed through the API or CLI.

Validation: 95 backend tests, 48 browser tests, production build and Git whitespace
checks passed. The production bundle retains its existing size advisory.
