-- Synthetic evaluation fixtures for PostgreSQL 14+.
-- Run after evaluations_db_DDL.sql in a development database.
-- Rerunnable: existing fixture keys are preserved, never overwritten.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog;

INSERT INTO evaluation.multiple_choice_questions
(dataset,dataset_revision,split,source_question_id,question_text,subject,options,correct_option,metadata)
VALUES
('mock_mc','v1','test','q1','What is 2 + 2?','mathematics','{"A":"3","B":"4","C":"5","D":"6"}','B','{"synthetic":true}'),
('mock_mc','v1','test','q2','Which organ pumps blood?','biology','{"A":"Heart","B":"Lung","C":"Kidney","D":"Liver"}','A','{"synthetic":true}'),
('mock_mc','v1','test','q3','Which gas is most abundant in Earth’s atmosphere?','science','{"A":"Oxygen","B":"Carbon dioxide","C":"Nitrogen","D":"Helium"}','C','{"synthetic":true}')
ON CONFLICT (dataset,dataset_revision,split,source_question_id) DO NOTHING;

INSERT INTO evaluation.multiple_choice_runs
(id,baseline_run_id,mode,status,sample_id,dataset,dataset_revision,split,seed,prompt_version,parser_version,configuration,metadata)
VALUES
('mock-mc-baseline',NULL,'single','completed','mock-sample','mock_mc','v1','test',42,'v1','v1','{"model":"mock-model-a","temperature":0}','{"synthetic":true}'),
('mock-mc-debate','mock-mc-baseline','debate','running','mock-sample','mock_mc','v1','test',42,'v1','v1','{"rounds":2,"models":["mock-model-a","mock-model-b"],"judge":"mock-judge"}','{"synthetic":true}')
ON CONFLICT (id) DO NOTHING;

INSERT INTO evaluation.multiple_choice_results
(run_id,question_id,sample_position,status,selected_option,correct,resolution_method,checkpoint,metadata)
SELECT v.run_id,q.id,v.pos,v.status,v.answer,v.correct,v.method,'{}'::jsonb,'{"synthetic":true}'::jsonb
FROM (VALUES
('mock-mc-baseline','q1',0,'completed','B',true,'direct'),
('mock-mc-baseline','q2',1,'completed','A',true,'direct'),
('mock-mc-baseline','q3',2,'completed','A',false,'direct'),
('mock-mc-debate','q1',0,'completed','B',true,'judge'),
('mock-mc-debate','q2',1,'completed','A',true,'judge'),
('mock-mc-debate','q3',2,'pending',NULL,NULL,NULL)
) AS v(run_id,source_id,pos,status,answer,correct,method)
JOIN evaluation.multiple_choice_questions q ON q.dataset='mock_mc' AND q.dataset_revision='v1' AND q.split='test' AND q.source_question_id=v.source_id
ON CONFLICT DO NOTHING;

INSERT INTO evaluation.forecast_questions
(dataset,dataset_revision,source_item_id,question_text,background,resolution_criteria,information_cutoff,resolution_deadline,metadata)
SELECT 'mock_forecast','v1',v.id,v.question,'Fictional event for testing','Resolve using synthetic event record','2026-01-01 UTC'::timestamptz,'2026-06-01 UTC'::timestamptz,'{"synthetic":true}'::jsonb
FROM (VALUES ('f1','Will fictional project Alpha launch by June?'),('f2','Will fictional project Beta exceed its target?'),('f3','Will fictional project Gamma receive approval?')) v(id,question)
ON CONFLICT DO NOTHING;

INSERT INTO evaluation.forecast_resolutions (question_id,resolution_version,outcome,resolved_at,source,metadata)
SELECT id,'v1',source_item_id='f1','2026-06-01 UTC'::timestamptz,'Synthetic event record','{"synthetic":true}'::jsonb
FROM evaluation.forecast_questions WHERE dataset='mock_forecast' AND dataset_revision='v1' AND source_item_id IN ('f1','f2')
ON CONFLICT DO NOTHING;

INSERT INTO evaluation.forecast_runs (id,mode,status,manifest_hash,dataset,dataset_revision,configuration,metadata)
VALUES ('mock-fc-single','single','running',repeat('a',64),'mock_forecast','v1','{"model":"mock-model-a"}','{"synthetic":true}'),
('mock-fc-debate','debate','running',repeat('b',64),'mock_forecast','v1','{"rounds":2,"judge":"mock-judge"}','{"synthetic":true}')
ON CONFLICT DO NOTHING;

INSERT INTO evaluation.forecast_predictions
(run_id,question_id,sample_position,status,probability,predicted_at,resolution_version,scoring_version,brier_score,scored_at,metadata)
SELECT v.run_id,q.id,v.pos,v.status,v.p,CASE WHEN v.p IS NOT NULL THEN '2026-01-01 UTC'::timestamptz END,r.resolution_version,CASE WHEN r.outcome IS NOT NULL THEN 'brier-v1' END,
CASE WHEN r.outcome IS NOT NULL THEN power(v.p - CASE WHEN r.outcome THEN 1 ELSE 0 END,2) END,
CASE WHEN r.outcome IS NOT NULL THEN '2026-06-02 UTC'::timestamptz END,'{"synthetic":true}'::jsonb
FROM (VALUES ('mock-fc-single','f1',0,'completed',0.70),('mock-fc-single','f2',1,'completed',0.40),('mock-fc-single','f3',2,'completed',0.55),('mock-fc-debate','f1',0,'completed',0.85),('mock-fc-debate','f2',1,'completed',0.20),('mock-fc-debate','f3',2,'pending',NULL)) v(run_id,source_id,pos,status,p)
JOIN evaluation.forecast_questions q ON q.dataset='mock_forecast' AND q.dataset_revision='v1' AND q.source_item_id=v.source_id
LEFT JOIN evaluation.forecast_resolutions r ON r.question_id=q.id AND r.resolution_version='v1' AND v.p IS NOT NULL
ON CONFLICT DO NOTHING;

-- Successful attempts for each completed result/prediction.
INSERT INTO evaluation.model_attempts
(multiple_choice_result_id,forecast_prediction_id,stage_key,stage_position,attempt_number,agent_label,status,requested_model,reported_model,reported_provider,response_text,selected_option,probability,usage,cost_usd,latency_ms,started_at,completed_at,metadata)
SELECT id,NULL,'answer',0,1,'agent_a','completed','mock-model-a','mock-model-a','mock-provider',selected_option,selected_option,NULL,'{"input_tokens":100,"output_tokens":20}'::jsonb,0.001,500,'2026-01-01 00:00:00+00'::timestamptz,'2026-01-01 00:00:00.500+00'::timestamptz,'{"synthetic":true}'::jsonb
FROM evaluation.multiple_choice_results WHERE run_id IN ('mock-mc-baseline','mock-mc-debate') AND status='completed'
UNION ALL
SELECT NULL,id,'forecast',0,1,'agent_a','completed','mock-model-a','mock-model-a','mock-provider',probability::text,NULL,probability,'{"input_tokens":150,"output_tokens":30}'::jsonb,0.002,800,'2026-01-01 00:00:00+00'::timestamptz,'2026-01-01 00:00:00.800+00'::timestamptz,'{"synthetic":true}'::jsonb
FROM evaluation.forecast_predictions WHERE run_id IN ('mock-fc-single','mock-fc-debate') AND status='completed'
ON CONFLICT DO NOTHING;

-- Failed attempt followed by a successful retry on a separate stage.
INSERT INTO evaluation.model_attempts (multiple_choice_result_id,stage_key,stage_position,attempt_number,agent_label,status,requested_model,error_details,selected_option,response_text,latency_ms,metadata)
SELECT r.id,'judge',1,v.n,'judge',v.status,'mock-judge',v.error::jsonb,v.answer,v.answer,v.latency,'{"synthetic":true}'::jsonb
FROM evaluation.multiple_choice_results r
CROSS JOIN (VALUES (1,'failed','{"code":429,"message":"Synthetic rate limit"}',NULL,100),(2,'completed',NULL,'B',650)) v(n,status,error,answer,latency)
WHERE r.run_id='mock-mc-debate' AND r.sample_position=0
ON CONFLICT DO NOTHING;

COMMIT;

-- Read-only verification queries.
SELECT run_id,count(*) AS samples,count(correct) AS graded,avg(correct::int) AS accuracy
FROM evaluation.multiple_choice_results WHERE run_id IN ('mock-mc-baseline','mock-mc-debate') GROUP BY run_id ORDER BY run_id;
SELECT run_id,count(*) AS samples,count(brier_score) AS scored,avg(brier_score) AS mean_brier
FROM evaluation.forecast_predictions WHERE run_id IN ('mock-fc-single','mock-fc-debate') GROUP BY run_id ORDER BY run_id;
