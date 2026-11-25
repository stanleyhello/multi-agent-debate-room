-- Add storage for multiple-choice evaluations and forecasting to research_db.
-- Apply once with a migration role. Runtime access for evaluation storage is a separate rollout step.
BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $verify_database$
BEGIN
    IF current_database() <> 'research_db' THEN
        RAISE EXCEPTION 'Expected research_db, connected to %', current_database();
    END IF;
END;
$verify_database$;

CREATE SCHEMA evaluation;

CREATE TABLE evaluation.multiple_choice_questions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset text NOT NULL,
    dataset_revision text NOT NULL,
    split text NOT NULL,
    source_question_id text NOT NULL,
    question_text text NOT NULL,
    subject text,
    -- Array order is the option order shown to the model. Unscored questions have no key.
    options jsonb NOT NULL CHECK (jsonb_typeof(options) = 'array'),
    correct_option text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (dataset, dataset_revision, split, source_question_id)
);

CREATE TABLE evaluation.multiple_choice_runs (
    id text PRIMARY KEY,
    baseline_run_id text REFERENCES evaluation.multiple_choice_runs (id) DEFERRABLE INITIALLY DEFERRED,
    mode text NOT NULL,
    status text NOT NULL DEFAULT 'pending',
    sample_id text NOT NULL,
    dataset text NOT NULL,
    dataset_revision text NOT NULL,
    split text NOT NULL,
    sample_sha256 text,
    seed bigint NOT NULL,
    prompt_version text,
    parser_version text,
    configuration jsonb NOT NULL CHECK (jsonb_typeof(configuration) = 'object'),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    pause_requested boolean NOT NULL DEFAULT false,
    worker_id text,
    lease_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((worker_id IS NULL) = (lease_expires_at IS NULL))
);

CREATE INDEX multiple_choice_runs_sample_idx ON evaluation.multiple_choice_runs (sample_id);

CREATE TABLE evaluation.multiple_choice_results (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id text NOT NULL REFERENCES evaluation.multiple_choice_runs (id),
    question_id bigint NOT NULL REFERENCES evaluation.multiple_choice_questions (id),
    sample_position integer NOT NULL CHECK (sample_position >= 0),
    status text NOT NULL DEFAULT 'pending',
    selected_option text,
    correct boolean,
    resolution_method text,
    checkpoint jsonb NOT NULL DEFAULT '{}'::jsonb,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, sample_position),
    UNIQUE (run_id, question_id)
);

CREATE TABLE evaluation.forecast_questions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset text NOT NULL,
    dataset_revision text NOT NULL,
    source_item_id text NOT NULL,
    source_event_id text,
    question_text text NOT NULL,
    background text,
    resolution_criteria text,
    information_cutoff timestamptz,
    resolution_deadline timestamptz,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (dataset, dataset_revision, source_item_id)
);

CREATE TABLE evaluation.forecast_resolutions (
    question_id bigint NOT NULL REFERENCES evaluation.forecast_questions (id),
    resolution_version text NOT NULL,
    outcome boolean NOT NULL,
    resolved_at timestamptz,
    source text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (question_id, resolution_version)
);

CREATE TABLE evaluation.forecast_runs (
    id text PRIMARY KEY,
    mode text NOT NULL,
    status text NOT NULL DEFAULT 'pending',
    manifest_hash text NOT NULL,
    dataset text NOT NULL,
    dataset_revision text NOT NULL,
    configuration jsonb NOT NULL CHECK (jsonb_typeof(configuration) = 'object'),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    worker_id text,
    lease_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((worker_id IS NULL) = (lease_expires_at IS NULL))
);

CREATE INDEX forecast_runs_manifest_idx ON evaluation.forecast_runs (manifest_hash);

CREATE TABLE evaluation.forecast_predictions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id text NOT NULL REFERENCES evaluation.forecast_runs (id),
    question_id bigint NOT NULL REFERENCES evaluation.forecast_questions (id),
    sample_position integer NOT NULL CHECK (sample_position >= 0),
    status text NOT NULL DEFAULT 'pending',
    probability numeric CHECK (probability BETWEEN 0 AND 1),
    predicted_at timestamptz,
    resolution_version text,
    scoring_version text,
    brier_score numeric CHECK (brier_score BETWEEN 0 AND 1),
    scored_at timestamptz,
    checkpoint jsonb NOT NULL DEFAULT '{}'::jsonb,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, sample_position),
    UNIQUE (run_id, question_id),
    FOREIGN KEY (question_id, resolution_version)
        REFERENCES evaluation.forecast_resolutions (question_id, resolution_version),
    CHECK (num_nonnulls(resolution_version, scoring_version, brier_score, scored_at) IN (0, 4)),
    CHECK (brier_score IS NULL OR probability IS NOT NULL)
);

CREATE TABLE evaluation.model_attempts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    multiple_choice_result_id bigint REFERENCES evaluation.multiple_choice_results (id),
    forecast_prediction_id bigint REFERENCES evaluation.forecast_predictions (id),
    reused_from_attempt_id bigint REFERENCES evaluation.model_attempts (id),
    stage_key text NOT NULL,
    stage_position integer NOT NULL CHECK (stage_position >= 0),
    attempt_number integer NOT NULL CHECK (attempt_number > 0),
    agent_label text NOT NULL,
    status text NOT NULL CHECK (status IN ('in_flight', 'answered', 'invalid', 'error')),
    requested_model text NOT NULL,
    reported_model text,
    reported_provider text,
    provider_response_id text,
    request_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    response_text text,
    selected_option text,
    probability numeric CHECK (probability BETWEEN 0 AND 1),
    finish_reason text,
    error_details jsonb,
    usage jsonb NOT NULL DEFAULT '{}'::jsonb,
    cost_usd numeric CHECK (cost_usd >= 0 AND cost_usd < 'Infinity'::numeric),
    latency_ms bigint CHECK (latency_ms >= 0),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz,
    completed_at timestamptz,
    CHECK (num_nonnulls(multiple_choice_result_id, forecast_prediction_id) = 1),
    UNIQUE (multiple_choice_result_id, stage_key, attempt_number),
    UNIQUE (forecast_prediction_id, stage_key, attempt_number)
);

COMMIT;
