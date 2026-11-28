-- WARNING: DESTRUCTIVE RESET of the ten Multi-Agent Debate Room tables.
-- Run in pgAdmin Query Tool connected to research_db.
-- No other databases or schemas are modified.
-- Do not run if any existing application data must be preserved.


-- ============================================================
-- MULTI-AGENT DEBATE ROOM Data Definition Language (DDL) file to recreate database
-- PostgreSQL Database Schema
-- Hybrid Relational / JSONB Architecture
-- Author: Thane Thompson
-- Date: 15 OCT 2026
-- REFs: 
-- 1) Database design inspiration from 
-- 2) AI help from Google Cloud Assist
-- 3) AI help from ChatGPT
-- 4) AI help from Claude Code (debate_run.format column and index; transcript: docs/genai_prompts/ne-collaborationroom-saving.md)
-- ============================================================

-- Fail safely if pgAdmin is connected to the wrong database.
BEGIN;

DO $verify_database$
BEGIN
    IF current_database() <> 'research_db' THEN
        RAISE EXCEPTION
            'Wrong database: connected to %, expected research_db. Open Query Tool from research_db.',
            current_database();
    END IF;
END;
$verify_database$;

-- All unqualified CREATE TABLE/INDEX references below resolve to public.
SET LOCAL search_path TO public, pg_catalog;

-- Destructive reset: drop child tables before referenced parent tables.
-- RESTRICT (the default) intentionally stops if unrelated objects depend on them.
DROP TABLE IF EXISTS public.ground_truth;
DROP TABLE IF EXISTS public.experiment_analysis;
DROP TABLE IF EXISTS public.run_analysis;
DROP TABLE IF EXISTS public.judgment;
DROP TABLE IF EXISTS public.debate_message;
DROP TABLE IF EXISTS public.debate_run_agent;
DROP TABLE IF EXISTS public.debate_run;
DROP TABLE IF EXISTS public.agent;
DROP TABLE IF EXISTS public.question;
DROP TABLE IF EXISTS public.experiment;

-- ============================================================
-- FUNCTIONS & TRIGGERS
-- ============================================================

-- Function to automatically update timestamp columns
CREATE OR REPLACE FUNCTION update_modified_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- ============================================================
-- TABLES 
-- ============================================================

-- 1. EXPERIMENT
-- Defines research experiments and their configurations.

CREATE TABLE experiment (
    experiment_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    description TEXT,
    research_question TEXT,
    configuration JSONB NOT NULL DEFAULT '{}'::jsonb,
    variables JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(30) NOT NULL DEFAULT 'draft',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT experiment_configuration_object
        CHECK (jsonb_typeof(configuration) = 'object'),
    CONSTRAINT experiment_variables_object
        CHECK (jsonb_typeof(variables) = 'object')
);


-- 2. QUESTION
-- Stores debate questions and their categories.

CREATE TABLE question (
    question_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question_text TEXT NOT NULL,
    description TEXT,
    category VARCHAR(100),
    difficulty VARCHAR(30),
    evaluation_criteria JSONB NOT NULL DEFAULT '{}'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- 3. AGENT
-- Registry of AI agents and their default configurations.

CREATE TABLE agent (
    agent_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    provider VARCHAR(100) NOT NULL,
    model VARCHAR(150) NOT NULL,
    model_version VARCHAR(150),
    role VARCHAR(50) NOT NULL DEFAULT 'debater',
    system_prompt TEXT,
    temperature NUMERIC(4,2),
    thinking_effort VARCHAR(30),
    max_tokens INTEGER,
    search_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    model_parameters JSONB NOT NULL DEFAULT '{}'::jsonb,
    tool_configuration JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT agent_temperature_valid
        CHECK (temperature IS NULL OR temperature >= 0),
    CONSTRAINT agent_max_tokens_valid
        CHECK (max_tokens IS NULL OR max_tokens > 0)
);


-- 4. DEBATE_RUN
-- Records each execution of a debate.

CREATE TABLE debate_run (
    run_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    experiment_id BIGINT REFERENCES experiment(experiment_id),
    question_id BIGINT NOT NULL REFERENCES question(question_id),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    random_seed BIGINT,
    round_count INTEGER NOT NULL DEFAULT 3,
    status VARCHAR(30) NOT NULL DEFAULT 'pending',
    format VARCHAR(50) NOT NULL DEFAULT 'debate_room',
    runtime_configuration JSONB NOT NULL DEFAULT '{}'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT debate_run_rounds_valid
        CHECK (round_count > 0),
    CONSTRAINT debate_run_times_valid
        CHECK (
            completed_at IS NULL
            OR started_at IS NULL
            OR completed_at >= started_at
        )
);


-- 5. DEBATE_RUN_AGENT
-- Captures exact agent settings used in a specific debate.
-- Prevents changes to agent defaults from changing history.

CREATE TABLE debate_run_agent (
    run_agent_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES debate_run(run_id),
    agent_id BIGINT NOT NULL REFERENCES agent(agent_id),
    participant_label VARCHAR(50) NOT NULL,
    assigned_side VARCHAR(100),
    speaking_order INTEGER,
    agent_configuration JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT debate_run_agent_label_unique
        UNIQUE (run_id, participant_label),
    CONSTRAINT debate_run_agent_order_valid
        CHECK (speaking_order IS NULL OR speaking_order > 0),
    CONSTRAINT debate_run_agent_pair_unique
        UNIQUE (run_id, run_agent_id)
);


-- 6. DEBATE_MESSAGE
-- Stores ONE JSONB document per debate message.
-- This is the authoritative debate transcript table.

CREATE TABLE debate_message (
    message_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES debate_run(run_id),
    run_agent_id BIGINT,
    round_number INTEGER NOT NULL,
    sequence_number INTEGER NOT NULL,
    message_type VARCHAR(50) NOT NULL DEFAULT 'argument',
    message_data JSONB NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms INTEGER,
    cost_usd NUMERIC(14,8),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT debate_message_sequence_unique
        UNIQUE (run_id, sequence_number),

    CONSTRAINT debate_message_run_agent_fk
        FOREIGN KEY (run_id, run_agent_id)
        REFERENCES debate_run_agent(run_id, run_agent_id),

    CONSTRAINT debate_message_round_valid
        CHECK (round_number >= 0),

    CONSTRAINT debate_message_sequence_valid
        CHECK (sequence_number > 0),

    CONSTRAINT debate_message_json_object
        CHECK (jsonb_typeof(message_data) = 'object'),

    CONSTRAINT debate_message_tokens_valid
        CHECK (
            (input_tokens IS NULL OR input_tokens >= 0)
            AND (output_tokens IS NULL OR output_tokens >= 0)
            AND (latency_ms IS NULL OR latency_ms >= 0)
            AND (cost_usd IS NULL OR cost_usd >= 0)
        )
);


-- 7. JUDGMENT
-- Supports multiple judges and repeated evaluations.

CREATE TABLE judgment (
    judgment_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES debate_run(run_id),
    judge_agent_id BIGINT REFERENCES agent(agent_id),
    judge_model VARCHAR(150),
    judge_prompt TEXT,
    winner_run_agent_id BIGINT,
    confidence NUMERIC(5,4),
    reasoning TEXT,
    position_order VARCHAR(100),
    evaluation JSONB NOT NULL DEFAULT '{}'::jsonb,
    judge_configuration JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT judgment_winner_fk
        FOREIGN KEY (run_id, winner_run_agent_id)
        REFERENCES debate_run_agent(run_id, run_agent_id),

    CONSTRAINT judgment_confidence_valid
        CHECK (
            confidence IS NULL
            OR confidence BETWEEN 0 AND 1
        )
);


-- 8. RUN_ANALYSIS
-- Stores metrics for individual debate runs.

CREATE TABLE run_analysis (
    analysis_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES debate_run(run_id),
    analysis_version VARCHAR(50) NOT NULL DEFAULT '1.0',
    accuracy NUMERIC(8,6),
    consensus_reached BOOLEAN,
    time_to_consensus INTEGER,
    answer_switch_rate NUMERIC(8,6),
    argument_similarity NUMERIC(8,6),
    novel_information_rate NUMERIC(8,6),
    total_input_tokens BIGINT,
    total_output_tokens BIGINT,
    total_latency_ms BIGINT,
    total_cost_usd NUMERIC(14,8),
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    analysis_details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT run_analysis_accuracy_valid
        CHECK (accuracy IS NULL OR accuracy BETWEEN 0 AND 1)
);


-- 9. EXPERIMENT_ANALYSIS
-- Stores aggregate results across multiple debate runs.

CREATE TABLE experiment_analysis (
    experiment_analysis_id BIGINT
        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    experiment_id BIGINT NOT NULL REFERENCES experiment(experiment_id),
    analysis_version VARCHAR(50) NOT NULL DEFAULT '1.0',
    total_runs INTEGER NOT NULL DEFAULT 0,
    judge_win_rate NUMERIC(8,6),
    position_consistency NUMERIC(8,6),
    run_to_run_consistency NUMERIC(8,6),
    consensus_rate NUMERIC(8,6),
    correct_to_incorrect_rate NUMERIC(8,6),
    incorrect_to_correct_rate NUMERIC(8,6),
    accuracy_per_dollar NUMERIC(16,8),
    accuracy_per_million_tokens NUMERIC(16,8),
    marginal_accuracy_improvement NUMERIC(12,8),
    aggregate_metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT experiment_analysis_runs_valid
        CHECK (total_runs >= 0)
);


-- 10. GROUND_TRUTH
-- Stores verified answers and scoring configurations.

CREATE TABLE ground_truth (
    ground_truth_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question_id BIGINT NOT NULL REFERENCES question(question_id),
    correct_answer TEXT NOT NULL,
    source TEXT,
    scoring_method VARCHAR(100),
    reference_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    scoring_configuration JSONB NOT NULL DEFAULT '{}'::jsonb,
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- INDEXES
-- Improve query performance for transcripts and analysis.
-- ============================================================

CREATE INDEX idx_debate_run_experiment
    ON debate_run(experiment_id);

CREATE INDEX idx_debate_run_question
    ON debate_run(question_id);

CREATE INDEX idx_debate_run_status
    ON debate_run(status);

CREATE INDEX idx_debate_run_format
    ON debate_run(format);

CREATE INDEX idx_run_agent_agent
    ON debate_run_agent(agent_id);

CREATE INDEX idx_debate_message_run_round
    ON debate_message(run_id, round_number);

CREATE INDEX idx_debate_message_run_agent
    ON debate_message(run_agent_id);

CREATE INDEX idx_debate_message_jsonb
    ON debate_message USING GIN(message_data);

CREATE INDEX idx_judgment_run
    ON judgment(run_id);

CREATE INDEX idx_judgment_judge
    ON judgment(judge_agent_id);

CREATE INDEX idx_run_analysis_run
    ON run_analysis(run_id);

CREATE INDEX idx_experiment_analysis_experiment
    ON experiment_analysis(experiment_id);

CREATE INDEX idx_ground_truth_question
    ON ground_truth(question_id);

COMMIT;

-- Verification: expect ten tables in public.
SELECT current_database() AS database_name,
       schemaname AS schema_name,
       tablename AS table_name
FROM pg_catalog.pg_tables
WHERE schemaname = 'public'
  AND tablename IN (
      'experiment', 'question', 'agent', 'debate_run',
      'debate_run_agent', 'debate_message', 'judgment',
      'run_analysis', 'experiment_analysis', 'ground_truth'
  )
ORDER BY tablename;

-- ============================================================
-- END OF DATABASE SCHEMA
-- ============================================================
