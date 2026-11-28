-- evaluations_db_DDL.sql
-- PostgreSQL 14+ | Non-destructive initial installation
-- Run with stop-on-error enabled. Not an upgrade migration.
BEGIN;

-- Fresh installation only. Existing tables cause a safe rollback.
CREATE SCHEMA IF NOT EXISTS evaluation;
SET LOCAL lock_timeout = '10s';
SET LOCAL search_path = pg_catalog;



CREATE TABLE evaluation.forecast_predictions
(
    id bigint NOT NULL GENERATED ALWAYS AS IDENTITY ( INCREMENT 1 START 1 MINVALUE 1 MAXVALUE 9223372036854775807 CACHE 1 ),
    run_id text COLLATE pg_catalog."default" NOT NULL,
    question_id bigint NOT NULL,
    sample_position integer NOT NULL,
    status text COLLATE pg_catalog."default" NOT NULL DEFAULT 'pending'::text,
    probability numeric,
    predicted_at timestamp with time zone,
    resolution_version text COLLATE pg_catalog."default",
    scoring_version text COLLATE pg_catalog."default",
    brier_score numeric,
    scored_at timestamp with time zone,
    checkpoint jsonb NOT NULL DEFAULT '{}'::jsonb,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT forecast_predictions_pkey PRIMARY KEY (id),
    CONSTRAINT forecast_predictions_run_id_question_id_key UNIQUE (run_id, question_id),
    CONSTRAINT forecast_predictions_run_id_sample_position_key UNIQUE (run_id, sample_position)
);

CREATE TABLE evaluation.forecast_questions
(
    id bigint NOT NULL GENERATED ALWAYS AS IDENTITY ( INCREMENT 1 START 1 MINVALUE 1 MAXVALUE 9223372036854775807 CACHE 1 ),
    dataset text COLLATE pg_catalog."default" NOT NULL,
    dataset_revision text COLLATE pg_catalog."default" NOT NULL,
    source_item_id text COLLATE pg_catalog."default" NOT NULL,
    source_event_id text COLLATE pg_catalog."default",
    question_text text COLLATE pg_catalog."default" NOT NULL,
    background text COLLATE pg_catalog."default",
    resolution_criteria text COLLATE pg_catalog."default",
    information_cutoff timestamp with time zone,
    resolution_deadline timestamp with time zone,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT forecast_questions_pkey PRIMARY KEY (id),
    CONSTRAINT forecast_questions_dataset_dataset_revision_source_item_id_key UNIQUE (dataset, dataset_revision, source_item_id)
);

CREATE TABLE evaluation.forecast_resolutions
(
    question_id bigint NOT NULL,
    resolution_version text COLLATE pg_catalog."default" NOT NULL,
    outcome boolean NOT NULL,
    resolved_at timestamp with time zone,
    source text COLLATE pg_catalog."default",
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT forecast_resolutions_pkey PRIMARY KEY (question_id, resolution_version)
);

CREATE TABLE evaluation.forecast_runs
(
    id text COLLATE pg_catalog."default" NOT NULL,
    mode text COLLATE pg_catalog."default" NOT NULL,
    status text COLLATE pg_catalog."default" NOT NULL DEFAULT 'pending'::text,
    manifest_hash text COLLATE pg_catalog."default" NOT NULL,
    dataset text COLLATE pg_catalog."default" NOT NULL,
    dataset_revision text COLLATE pg_catalog."default" NOT NULL,
    configuration jsonb NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    worker_id text COLLATE pg_catalog."default",
    lease_expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT forecast_runs_pkey PRIMARY KEY (id)
);

CREATE TABLE evaluation.model_attempts
(
    id bigint NOT NULL GENERATED ALWAYS AS IDENTITY ( INCREMENT 1 START 1 MINVALUE 1 MAXVALUE 9223372036854775807 CACHE 1 ),
    multiple_choice_result_id bigint,
    forecast_prediction_id bigint,
    reused_from_attempt_id bigint,
    stage_key text COLLATE pg_catalog."default" NOT NULL,
    stage_position integer NOT NULL,
    attempt_number integer NOT NULL,
    agent_label text COLLATE pg_catalog."default" NOT NULL,
    status text COLLATE pg_catalog."default" NOT NULL,
    requested_model text COLLATE pg_catalog."default" NOT NULL,
    reported_model text COLLATE pg_catalog."default",
    reported_provider text COLLATE pg_catalog."default",
    provider_response_id text COLLATE pg_catalog."default",
    request_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    response_text text COLLATE pg_catalog."default",
    selected_option text COLLATE pg_catalog."default",
    probability numeric,
    finish_reason text COLLATE pg_catalog."default",
    error_details jsonb,
    usage jsonb NOT NULL DEFAULT '{}'::jsonb,
    cost_usd numeric,
    latency_ms bigint,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    CONSTRAINT model_attempts_pkey PRIMARY KEY (id),
    CONSTRAINT model_attempts_forecast_prediction_id_stage_key_attempt_num_key UNIQUE (forecast_prediction_id, stage_key, attempt_number),
    CONSTRAINT model_attempts_multiple_choice_result_id_stage_key_attempt__key UNIQUE (multiple_choice_result_id, stage_key, attempt_number)
);

CREATE TABLE evaluation.multiple_choice_questions
(
    id bigint NOT NULL GENERATED ALWAYS AS IDENTITY ( INCREMENT 1 START 1 MINVALUE 1 MAXVALUE 9223372036854775807 CACHE 1 ),
    dataset text COLLATE pg_catalog."default" NOT NULL,
    dataset_revision text COLLATE pg_catalog."default" NOT NULL,
    split text COLLATE pg_catalog."default" NOT NULL,
    source_question_id text COLLATE pg_catalog."default" NOT NULL,
    question_text text COLLATE pg_catalog."default" NOT NULL,
    subject text COLLATE pg_catalog."default",
    options jsonb NOT NULL,
    correct_option text COLLATE pg_catalog."default",
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT multiple_choice_questions_pkey PRIMARY KEY (id),
    CONSTRAINT multiple_choice_questions_dataset_dataset_revision_split_so_key UNIQUE (dataset, dataset_revision, split, source_question_id)
);

CREATE TABLE evaluation.multiple_choice_results
(
    id bigint NOT NULL GENERATED ALWAYS AS IDENTITY ( INCREMENT 1 START 1 MINVALUE 1 MAXVALUE 9223372036854775807 CACHE 1 ),
    run_id text COLLATE pg_catalog."default" NOT NULL,
    question_id bigint NOT NULL,
    sample_position integer NOT NULL,
    status text COLLATE pg_catalog."default" NOT NULL DEFAULT 'pending'::text,
    selected_option text COLLATE pg_catalog."default",
    correct boolean,
    resolution_method text COLLATE pg_catalog."default",
    checkpoint jsonb NOT NULL DEFAULT '{}'::jsonb,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT multiple_choice_results_pkey PRIMARY KEY (id),
    CONSTRAINT multiple_choice_results_run_id_question_id_key UNIQUE (run_id, question_id),
    CONSTRAINT multiple_choice_results_run_id_sample_position_key UNIQUE (run_id, sample_position)
);

CREATE TABLE evaluation.multiple_choice_runs
(
    id text COLLATE pg_catalog."default" NOT NULL,
    baseline_run_id text COLLATE pg_catalog."default",
    mode text COLLATE pg_catalog."default" NOT NULL,
    status text COLLATE pg_catalog."default" NOT NULL DEFAULT 'pending'::text,
    sample_id text COLLATE pg_catalog."default" NOT NULL,
    dataset text COLLATE pg_catalog."default" NOT NULL,
    dataset_revision text COLLATE pg_catalog."default" NOT NULL,
    split text COLLATE pg_catalog."default" NOT NULL,
    sample_sha256 text COLLATE pg_catalog."default",
    seed bigint NOT NULL,
    prompt_version text COLLATE pg_catalog."default",
    parser_version text COLLATE pg_catalog."default",
    configuration jsonb NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    pause_requested boolean NOT NULL DEFAULT false,
    worker_id text COLLATE pg_catalog."default",
    lease_expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT multiple_choice_runs_pkey PRIMARY KEY (id)
);

ALTER TABLE evaluation.forecast_predictions
    ADD CONSTRAINT forecast_predictions_question_id_fkey FOREIGN KEY (question_id)
    REFERENCES evaluation.forecast_questions (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.forecast_predictions
    ADD CONSTRAINT forecast_predictions_question_id_resolution_version_fkey FOREIGN KEY (question_id, resolution_version)
    REFERENCES evaluation.forecast_resolutions (question_id, resolution_version) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.forecast_predictions
    ADD CONSTRAINT forecast_predictions_run_id_fkey FOREIGN KEY (run_id)
    REFERENCES evaluation.forecast_runs (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.forecast_resolutions
    ADD CONSTRAINT forecast_resolutions_question_id_fkey FOREIGN KEY (question_id)
    REFERENCES evaluation.forecast_questions (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.model_attempts
    ADD CONSTRAINT model_attempts_forecast_prediction_id_fkey FOREIGN KEY (forecast_prediction_id)
    REFERENCES evaluation.forecast_predictions (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.model_attempts
    ADD CONSTRAINT model_attempts_multiple_choice_result_id_fkey FOREIGN KEY (multiple_choice_result_id)
    REFERENCES evaluation.multiple_choice_results (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.model_attempts
    ADD CONSTRAINT model_attempts_reused_from_attempt_id_fkey FOREIGN KEY (reused_from_attempt_id)
    REFERENCES evaluation.model_attempts (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.multiple_choice_results
    ADD CONSTRAINT multiple_choice_results_question_id_fkey FOREIGN KEY (question_id)
    REFERENCES evaluation.multiple_choice_questions (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.multiple_choice_results
    ADD CONSTRAINT multiple_choice_results_run_id_fkey FOREIGN KEY (run_id)
    REFERENCES evaluation.multiple_choice_runs (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION;


ALTER TABLE evaluation.multiple_choice_runs
    ADD CONSTRAINT multiple_choice_runs_baseline_run_id_fkey FOREIGN KEY (baseline_run_id)
    REFERENCES evaluation.multiple_choice_runs (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE NO ACTION
    DEFERRABLE INITIALLY DEFERRED;


-- Integrity checks (nullable measurements remain nullable).
ALTER TABLE evaluation.forecast_predictions
    ADD CONSTRAINT ck_forecast_predictions_probability_range CHECK (probability BETWEEN 0 AND 1),
    ADD CONSTRAINT ck_forecast_predictions_brier_range CHECK (brier_score BETWEEN 0 AND 1),
    ADD CONSTRAINT ck_forecast_predictions_sample_position CHECK (sample_position >= 0);

ALTER TABLE evaluation.multiple_choice_results
    ADD CONSTRAINT ck_multiple_choice_results_sample_position CHECK (sample_position >= 0);

ALTER TABLE evaluation.model_attempts
    ADD CONSTRAINT ck_model_attempts_single_parent CHECK (num_nonnulls(multiple_choice_result_id, forecast_prediction_id) = 1),
    ADD CONSTRAINT ck_model_attempts_probability_range CHECK (probability BETWEEN 0 AND 1),
    ADD CONSTRAINT ck_model_attempts_cost_nonnegative CHECK (cost_usd >= 0),
    ADD CONSTRAINT ck_model_attempts_latency_nonnegative CHECK (latency_ms >= 0),
    ADD CONSTRAINT ck_model_attempts_attempt_number CHECK (attempt_number >= 0),
    ADD CONSTRAINT ck_model_attempts_stage_position CHECK (stage_position >= 0),
    ADD CONSTRAINT ck_model_attempts_time_order CHECK (completed_at >= started_at),
    ADD CONSTRAINT ck_model_attempts_no_self_reuse CHECK (reused_from_attempt_id <> id);

ALTER TABLE evaluation.multiple_choice_runs
    ADD CONSTRAINT ck_multiple_choice_runs_no_self_baseline CHECK (baseline_run_id <> id);

-- Supporting indexes for foreign keys and worker queries.
CREATE INDEX ix_forecast_predictions_question_id_resolution_version ON evaluation.forecast_predictions (question_id, resolution_version);
CREATE INDEX ix_forecast_predictions_run_id_status ON evaluation.forecast_predictions (run_id, status);
CREATE INDEX ix_multiple_choice_results_question_id ON evaluation.multiple_choice_results (question_id);
CREATE INDEX ix_multiple_choice_results_run_id_status ON evaluation.multiple_choice_results (run_id, status);
CREATE INDEX ix_model_attempts_reused_from_attempt_id ON evaluation.model_attempts (reused_from_attempt_id);
CREATE INDEX ix_multiple_choice_runs_baseline_run_id ON evaluation.multiple_choice_runs (baseline_run_id);
CREATE INDEX ix_multiple_choice_runs_status_lease_expires_at ON evaluation.multiple_choice_runs (status, lease_expires_at);
CREATE INDEX ix_forecast_runs_status_lease_expires_at ON evaluation.forecast_runs (status, lease_expires_at);

-- Automatically maintain existing update timestamps.
CREATE FUNCTION evaluation.set_updated_at() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_forecast_runs_updated_at BEFORE UPDATE ON evaluation.forecast_runs
FOR EACH ROW EXECUTE FUNCTION evaluation.set_updated_at();
CREATE TRIGGER trg_forecast_predictions_updated_at BEFORE UPDATE ON evaluation.forecast_predictions
FOR EACH ROW EXECUTE FUNCTION evaluation.set_updated_at();
CREATE TRIGGER trg_multiple_choice_runs_updated_at BEFORE UPDATE ON evaluation.multiple_choice_runs
FOR EACH ROW EXECUTE FUNCTION evaluation.set_updated_at();
CREATE TRIGGER trg_multiple_choice_results_updated_at BEFORE UPDATE ON evaluation.multiple_choice_results
FOR EACH ROW EXECUTE FUNCTION evaluation.set_updated_at();

COMMIT;
