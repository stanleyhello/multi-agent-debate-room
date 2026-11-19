-- Generative AI Code Citation: written with the help of Claude Code.
-- Transcript: docs/genai_prompts/ne-collaborationroom-saving.md
-- Adds debate_run.format so the archive can tell debate formats apart (debate_room, collaboration_room, ...).
-- A column (not metadata) so the archive can filter and index it. Existing rows are all debates; runs whose saved system prompt contains the collaboration marker are relabeled.
BEGIN;
ALTER TABLE debate_run ADD COLUMN IF NOT EXISTS format VARCHAR(50) NOT NULL DEFAULT 'debate_room';
UPDATE debate_run SET format = 'collaboration_room'
WHERE format = 'debate_room' AND EXISTS (
    SELECT 1 FROM debate_message m
    WHERE m.run_id = debate_run.run_id AND m.message_data #>> '{request,system}' LIKE '%AGREED:%');
CREATE INDEX IF NOT EXISTS idx_debate_run_format ON debate_run(format);
COMMIT;
