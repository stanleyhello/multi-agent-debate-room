import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from db.mmlu_history import read_records


class HistoricalJudgeTranscriptTest(unittest.IsolatedAsyncioTestCase):
    async def test_archived_turns_do_not_become_model_attempts(self):
        created = datetime.now(timezone.utc)
        row = {
            "metadata": {"header": {"archive_only": True}}, "id": "old-run", "mode": "debate",
            "status": "completed", "sample_id": "sample", "dataset": "TIGER-Lab/MMLU-Pro",
            "dataset_revision": "revision", "split": "test", "sample_sha256": "fingerprint",
            "prompt_version": "prompt", "parser_version": "parser", "configuration": {},
            "created_at": created, "updated_at": created,
        }
        archived = [
            {"type": "message", "speaker": "Agent A", "content": "Original argument."},
            {"type": "message", "speaker": "Judge", "content": "New verdict."},
        ]
        item = {
            "source_question_id": "1", "question_text": "Question?", "subject": "Test", "options": ["Yes", "No"],
            "correct_option": "A", "question_metadata": {}, "status": "answered", "correct": True,
            "selected_option": "A", "metadata": {"result": {}, "prompt": "Question?", "archived_turns": archived},
        }
        call = {
            "metadata": {"attempt": {"question_id": 1, "status": "answered", "speaker": "Judge"},
                         "content_key": "content", "turn": True},
            "response_text": "New verdict.", "request_payload": {},
        }
        conn = AsyncMock()
        conn.fetch.side_effect = [[item], [call]]
        run = await read_records(conn, row, live=True)
        self.assertEqual(run["debates"], {"1": archived})
        self.assertEqual(len(run["attempts"]), 1)
        self.assertEqual(run["attempts"][0]["speaker"], "Judge")
