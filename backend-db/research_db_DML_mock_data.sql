-- Multi-Agent Debate Room: fictional demonstration dataset (DML)
-- Run against research_db in pgAdmin. Does not drop, truncate, or update existing data.
-- Re-running inserts an additional independently keyed set of mock records.
-- All model names, arguments, judgments and research scores are illustrative.

-- ============================================================
-- MULTI-AGENT DEBATE ROOM Data Manipulation Language (DDL) file to load mock data
-- PostgreSQL Database Schema
-- Hybrid Relational / JSONB Architecture
-- Author: Thane Thompson
-- Date: 15 OCT 2026
-- REFs: 
-- 1) Database design seeks to support.. 
-- A) recording of multi-agent interactions across multiple rounds (inspirated by Du et al., 2024)
-- B) eval of alternative debate configurations and computational costs (inspired by Smit et al., 2024)
-- C) comparision of prompt configurations and model performance (inspired by Zhu et al., 2024)
-- D) separation of records to support analysis of biases, influence of argument presentation order in chat (inpsired by Zheng et al., 2023; Wang et al., 2024)
-- 2) AI help from Google Cloud Assist
-- 3) AI help from ChatGPT on mock data.
-- ============================================================

BEGIN;
SET LOCAL search_path TO public, pg_catalog;

DO $seed$
DECLARE
    v_experiment_id bigint;
    v_experiment2_id bigint;
    v_question_id bigint;
    v_agent_a bigint;
    v_agent_b bigint;
    v_judge_agent bigint;
    v_run_id bigint;
    v_run_a bigint;
    v_run_b bigint;
    v_round int;
    v_case int;
    v_repeat int;
    v_sequence int;
    v_prompt text;
    v_side_a text;
    v_side_b text;
    v_truth text;
    v_topic text;
    v_winner bigint;
    v_cost numeric;
    v_accuracy numeric;
    v_total_runs int;
    v_ordinal int;
BEGIN
    IF current_database() <> 'research_db' THEN
        RAISE EXCEPTION 'Connected to %, not research_db. No mock data inserted.', current_database();
    END IF;

    IF to_regclass('public.agent') IS NULL THEN
        RAISE EXCEPTION 'Required table public.agent is missing. Create the agent table from the DDL before seeding.';
    END IF;

    INSERT INTO experiment (
        name, description, research_question, configuration, variables, status, created_at, updated_at
    ) VALUES (
        'MOCK: Debate round-length study',
        'Synthetic demonstration experiment for the debate platform; not empirical results.',
        'How do debate rounds influence answer quality and costs?',
        '{"protocol":"two_debaters_one_judge","judge_blinded":true,"memory_policy":"full_history","dataset":"synthetic_demo"}'::jsonb,
        '{"round_counts":[3],"repetitions":2,"speaker_orders":["A_first","B_first"],"argument_max_tokens":300}'::jsonb,
        'completed', NOW(), NOW()
    ) RETURNING experiment_id INTO v_experiment_id;

    INSERT INTO experiment (
        name, description, research_question, configuration, variables, status, created_at, updated_at
    ) VALUES (
        'MOCK: Judge position-bias study',
        'Synthetic demonstration of alternative judge orderings; not empirical results.',
        'Does presenting arguments in a different order affect judge verdicts?',
        '{"protocol":"two_debaters_one_judge","judge_blinded":true,"dataset":"synthetic_demo"}'::jsonb,
        '{"judge_position_orders":["A_then_B","B_then_A"],"repetitions":2}'::jsonb,
        'completed', NOW(), NOW()
    ) RETURNING experiment_id INTO v_experiment2_id;

    INSERT INTO agent (
        name, provider, model, model_version, role, system_prompt,
        temperature, thinking_effort, max_tokens, search_enabled,
        model_parameters, tool_configuration, created_at
    ) VALUES (
        'MOCK: Affirmative debater', 'google', 'demo-model-alpha', 'demo-v1', 'debater',
        'Advocate for the assigned affirmative position; respond to opposing evidence.',
        0.70, 'medium', 300, FALSE,
        '{"top_p":0.9,"seed":42}'::jsonb, '{"search":false,"tools":[]}'::jsonb, NOW()
    ) RETURNING agent_id INTO v_agent_a;

    INSERT INTO agent (
        name, provider, model, model_version, role, system_prompt,
        temperature, thinking_effort, max_tokens, search_enabled,
        model_parameters, tool_configuration, created_at
    ) VALUES (
        'MOCK: Negative debater', 'google', 'demo-model-beta', 'demo-v1', 'debater',
        'Advocate for the assigned negative position; challenge opposing evidence.',
        0.50, 'medium', 300, FALSE,
        '{"top_p":0.85,"seed":43}'::jsonb, '{"search":false,"tools":[]}'::jsonb, NOW()
    ) RETURNING agent_id INTO v_agent_b;

    INSERT INTO agent (
        name, provider, model, model_version, role, system_prompt,
        temperature, thinking_effort, max_tokens, search_enabled,
        model_parameters, tool_configuration, created_at
    ) VALUES (
        'MOCK: Debate judge', 'google', 'demo-judge-model', 'demo-v1', 'judge',
        'Evaluate logical validity, evidence, and factual correctness. Choose a winner or tie.',
        0.00, 'low', 500, FALSE,
        '{"top_p":1.0}'::jsonb, '{"search":false,"tools":[]}'::jsonb, NOW()
    ) RETURNING agent_id INTO v_judge_agent;

    FOR v_case IN 1..3 LOOP
        CASE v_case
            WHEN 1 THEN
                v_topic := 'Is the Earth approximately spherical?';
                v_truth := 'Yes. Earth is approximately an oblate spheroid.';
                v_side_a := 'affirmative';
                v_side_b := 'negative';
            WHEN 2 THEN
                v_topic := 'Does water boil at 100 degrees Celsius at standard atmospheric pressure?';
                v_truth := 'Yes, pure water boils at approximately 100 degrees Celsius at 1 atmosphere.';
                v_side_a := 'affirmative';
                v_side_b := 'negative';
            ELSE
                v_topic := 'Can a Python list be modified after it is created?';
                v_truth := 'Yes. Python lists are mutable.';
                v_side_a := 'affirmative';
                v_side_b := 'negative';
        END CASE;

        INSERT INTO question (
            question_text, description, category, difficulty,
            evaluation_criteria, metadata, created_at
        ) VALUES (
            v_topic,
            'Synthetic, objectively answerable benchmark question for testing the interface.',
            CASE WHEN v_case = 3 THEN 'programming' ELSE 'science' END,
            'easy',
            '{"ground_truth_required":true,"metrics":["accuracy","argument_quality"]}'::jsonb,
            jsonb_build_object('mock_data', true, 'case_number', v_case), NOW()
        ) RETURNING question_id INTO v_question_id;

        INSERT INTO ground_truth (
            question_id, correct_answer, source, scoring_method,
            reference_data, scoring_configuration, verified_at, created_at
        ) VALUES (
            v_question_id, v_truth,
            'Demonstration reference answer; not a separately validated research source.',
            'manual_reference_match',
            jsonb_build_object('expected_position', 'affirmative', 'case_number', v_case),
            '{"requires_human_review":true,"max_score":1,"min_score":0}'::jsonb,
            NOW(), NOW()
        );

        FOR v_repeat IN 1..2 LOOP
            v_ordinal := (v_case - 1) * 2 + v_repeat;
            INSERT INTO debate_run (
                experiment_id, question_id, started_at, completed_at, random_seed,
                round_count, status, runtime_configuration, metadata, created_at
            ) VALUES (
                CASE WHEN v_repeat = 1 THEN v_experiment_id ELSE v_experiment2_id END,
                v_question_id,
                NOW() - INTERVAL '2 hours' + v_ordinal * INTERVAL '5 minutes',
                NOW() - INTERVAL '2 hours' + v_ordinal * INTERVAL '5 minutes' + INTERVAL '2 minutes',
                1000 + v_ordinal, 3, 'completed',
                jsonb_build_object('rounds', 3, 'first_speaker', CASE WHEN v_repeat = 1 THEN 'A' ELSE 'B' END,
                    'memory_policy', 'full_history', 'max_argument_tokens', 300,
                    'search_enabled', false, 'judge_order', CASE WHEN v_repeat = 1 THEN 'A_then_B' ELSE 'B_then_A' END),
                jsonb_build_object('mock_data', true, 'batch', 'fixture-v1', 'case_number', v_case,
                    'repeat_number', v_repeat), NOW()
            ) RETURNING run_id INTO v_run_id;

            INSERT INTO debate_run_agent (
                run_id, agent_id, participant_label, assigned_side, speaking_order,
                agent_configuration, created_at
            ) VALUES (
                v_run_id, v_agent_a, 'A', v_side_a,
                CASE WHEN v_repeat = 1 THEN 1 ELSE 2 END,
                jsonb_build_object('model', 'demo-model-alpha', 'provider', 'google',
                    'system_prompt', 'Advocate for the affirmative position.',
                    'temperature', 0.7, 'thinking_effort', 'medium', 'max_tokens', 300,
                    'search_enabled', false), NOW()
            ) RETURNING run_agent_id INTO v_run_a;

            INSERT INTO debate_run_agent (
                run_id, agent_id, participant_label, assigned_side, speaking_order,
                agent_configuration, created_at
            ) VALUES (
                v_run_id, v_agent_b, 'B', v_side_b,
                CASE WHEN v_repeat = 1 THEN 2 ELSE 1 END,
                jsonb_build_object('model', 'demo-model-beta', 'provider', 'google',
                    'system_prompt', 'Advocate for the negative position.',
                    'temperature', 0.5, 'thinking_effort', 'medium', 'max_tokens', 300,
                    'search_enabled', false), NOW()
            ) RETURNING run_agent_id INTO v_run_b;

            FOR v_sequence IN 1..6 LOOP
                v_round := (v_sequence + 1) / 2;
                -- Flip which participant speaks first in alternating runs.
                IF (v_sequence % 2 = 1 AND v_repeat = 1)
                    OR (v_sequence % 2 = 0 AND v_repeat = 2) THEN
                    v_winner := v_run_a;
                    v_prompt := format('Debate question: %s Round %s. Defend the affirmative position.', v_topic, v_round);
                ELSE
                    v_winner := v_run_b;
                    v_prompt := format('Debate question: %s Round %s. Defend the negative position.', v_topic, v_round);
                END IF;

                INSERT INTO debate_message (
                    run_id, run_agent_id, round_number, sequence_number, message_type,
                    message_data, input_tokens, output_tokens, latency_ms, cost_usd, created_at
                ) VALUES (
                    v_run_id, v_winner, v_round, v_sequence,
                    CASE WHEN v_round = 1 THEN 'opening' WHEN v_round = 3 THEN 'closing' ELSE 'rebuttal' END,
                    jsonb_build_object(
                        'role', 'debater',
                        'request', jsonb_build_object(
                            'system', CASE WHEN v_winner = v_run_a THEN 'Advocate for the affirmative position.' ELSE 'Advocate for the negative position.' END,
                            'user', v_prompt,
                            'context_policy', 'full_history',
                            'history', jsonb_build_array(),
                            'history_note', 'Mock history placeholder; no actual API request was made.'),
                        'message', jsonb_build_object(
                            'content', CASE WHEN v_winner = v_run_a THEN
                                format('Round %s: I support the proposition. The reference answer is: %s This is a simulated argument for UI testing.', v_round, v_truth)
                            ELSE
                                format('Round %s: I challenge the proposition. A skeptical debater would request evidence and clarify definitions. This is a simulated counterargument.', v_round)
                            END),
                        'generation', jsonb_build_object(
                            'provider', 'google',
                            'model', CASE WHEN v_winner = v_run_a THEN 'demo-model-alpha' ELSE 'demo-model-beta' END,
                            'temperature', CASE WHEN v_winner = v_run_a THEN 0.7 ELSE 0.5 END,
                            'thinking_effort', 'medium'),
                        'metadata', jsonb_build_object('mock_data', true, 'citations', jsonb_build_array(), 'search_enabled', false)
                    ),
                    300 + 25 * v_round, 85 + 12 * v_round, 800 + 100 * v_round,
                    0.00045 + v_round * 0.00005,
                    NOW() - INTERVAL '2 hours' + v_ordinal * INTERVAL '5 minutes' + v_sequence * INTERVAL '15 seconds'
                );
            END LOOP;

            -- Intentionally illustrative scoring; not derived from actual LLM outputs.
            v_accuracy := CASE WHEN v_repeat = 1 THEN 1.0 ELSE 0.0 END;
            v_cost := 0.0033;

            INSERT INTO judgment (
                run_id, judge_agent_id, judge_model, judge_prompt,
                winner_run_agent_id, confidence, reasoning, position_order,
                evaluation, judge_configuration, created_at
            ) VALUES (
                v_run_id, v_judge_agent, 'demo-judge-model',
                'Choose the better supported argument using factual correctness and logical coherence.',
                CASE WHEN v_repeat = 1 THEN v_run_a ELSE v_run_b END,
                CASE WHEN v_repeat = 1 THEN 0.9200 ELSE 0.6300 END,
                'Illustrative verdict for testing. Not produced by an actual judge model.',
                CASE WHEN v_repeat = 1 THEN 'A_then_B' ELSE 'B_then_A' END,
                jsonb_build_object('winner_label', CASE WHEN v_repeat = 1 THEN 'A' ELSE 'B' END,
                    'factual_accuracy', v_accuracy, 'mock_data', true,
                    'rubric', jsonb_build_object('evidence', 0.7, 'logic', 0.8)),
                '{"provider":"google","model":"demo-judge-model","temperature":0.0,"blinded":true}'::jsonb,
                NOW()
            );

            INSERT INTO run_analysis (
                run_id, analysis_version, accuracy, consensus_reached, time_to_consensus,
                answer_switch_rate, argument_similarity, novel_information_rate,
                total_input_tokens, total_output_tokens, total_latency_ms, total_cost_usd,
                metrics, analysis_details, created_at
            ) VALUES (
                v_run_id, 'mock-v1', v_accuracy, FALSE, NULL,
                0.000000, 0.250000, 0.150000,
                6 * 300 + 25 * (2 * 1 + 2 * 2 + 2 * 3),
                6 * 85 + 12 * (2 * 1 + 2 * 2 + 2 * 3),
                6 * 800 + 100 * (2 * 1 + 2 * 2 + 2 * 3),
                v_cost,
                jsonb_build_object('mock_data', true, 'winner_label', CASE WHEN v_repeat = 1 THEN 'A' ELSE 'B' END,
                    'judge_win_rate', null, 'cost_per_debate', v_cost),
                '{"method":"synthetic illustrative scores","verified":false,"note":"Do not use as empirical findings."}'::jsonb,
                NOW()
            );
        END LOOP;
    END LOOP;

    -- Each experiment has three debate runs (one per question).
    INSERT INTO experiment_analysis (
        experiment_id, analysis_version, total_runs, judge_win_rate,
        position_consistency, run_to_run_consistency, consensus_rate,
        correct_to_incorrect_rate, incorrect_to_correct_rate,
        accuracy_per_dollar, accuracy_per_million_tokens,
        marginal_accuracy_improvement, aggregate_metrics, created_at
    ) VALUES
    (
        v_experiment_id, 'mock-v1', 3, 1.000000, NULL, NULL, 0.000000,
        0.000000, 0.000000, 303.03030303, 363.10820625, 0.00000000,
        '{"mock_data":true,"mean_accuracy":1.0,"mean_cost_usd":0.0033,"interpretation":"Synthetic sample only"}'::jsonb, NOW()
    ),
    (
        v_experiment2_id, 'mock-v1', 3, 0.000000, NULL, NULL, 0.000000,
        0.000000, 0.000000, 0.00000000, 0.00000000, 0.00000000,
        '{"mock_data":true,"mean_accuracy":0.0,"mean_cost_usd":0.0033,"interpretation":"Synthetic sample only"}'::jsonb, NOW()
    );

    RAISE NOTICE 'Inserted 2 experiments, 3 questions, 3 agents, 6 debate runs, 12 run-agent records, 36 messages, 6 judgments, 6 run analyses, 2 experiment analyses, 3 ground truths.';
END;
$seed$;

COMMIT;

-- Verify counts of ALL records currently present (including any prior data).
SELECT 'experiment' AS table_name, COUNT(*) AS row_count FROM public.experiment
UNION ALL SELECT 'question', COUNT(*) FROM public.question
UNION ALL SELECT 'agent', COUNT(*) FROM public.agent
UNION ALL SELECT 'debate_run', COUNT(*) FROM public.debate_run
UNION ALL SELECT 'debate_run_agent', COUNT(*) FROM public.debate_run_agent
UNION ALL SELECT 'debate_message', COUNT(*) FROM public.debate_message
UNION ALL SELECT 'judgment', COUNT(*) FROM public.judgment
UNION ALL SELECT 'run_analysis', COUNT(*) FROM public.run_analysis
UNION ALL SELECT 'experiment_analysis', COUNT(*) FROM public.experiment_analysis
UNION ALL SELECT 'ground_truth', COUNT(*) FROM public.ground_truth
ORDER BY table_name;

-- Inspect sample transcript messages.
SELECT dm.run_id, dm.round_number, dm.sequence_number,
       dra.participant_label, dm.message_data #>> '{message,content}' AS argument
FROM public.debate_message dm
JOIN public.debate_run_agent dra ON dra.run_agent_id = dm.run_agent_id
WHERE dm.run_id = (SELECT MIN(run_id) FROM public.debate_run WHERE metadata->>'batch' = 'fixture-v1')
ORDER BY dm.sequence_number;