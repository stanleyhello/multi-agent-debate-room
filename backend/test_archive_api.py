"""
File Name:   test_archive_api.py
AI Use Citation:
Assistance Tool:  Claude Code
Scope of Help:  Add format to the archive rows and test_list_format_filter
Transcript:  docs/genai_prompts/ne-collaborationroom-saving.md
"""
import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from main import app, get_conn

class ArchiveApiTest(unittest.TestCase):
    def setUp(self):
        async def connection():
            yield object()
        app.dependency_overrides[get_conn] = connection
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.row = dict(run_id=7, question_text='q', status='completed', round_count=2,
                        source='app', format='debate_room', participants=[])

    def test_list_pagination_and_serialization(self):
        query = AsyncMock(return_value=[{**self.row, 'winner': None}])
        with patch('main.debates.list_runs', query):
            response = self.client.get('/debates?limit=3&offset=20')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]['run_id'], 7)
        self.assertEqual(query.await_args.args[1:], (3, 20, None))
        self.assertEqual(response.json()[0]['format'], 'debate_room')
        for suffix in ('?limit=101', '?limit=0', '?offset=-1'):
            self.assertEqual(self.client.get('/debates'+suffix).status_code, 422)

    def test_list_format_filter(self):
        query = AsyncMock(return_value=[])
        with patch('main.debates.list_runs', query):
            self.assertEqual(self.client.get('/debates?format=collaboration_room').status_code, 200)
        self.assertEqual(query.await_args.args[3], 'collaboration_room')
        self.assertEqual(self.client.get('/debates?format=bogus').status_code, 422)

    def test_detail_and_not_found(self):
        with patch('main.debates.get_run_detail', AsyncMock(return_value={**self.row, 'messages': [], 'judgment': None})):
            self.assertEqual(self.client.get('/debates/7').json()['messages'], [])
        with patch('main.debates.get_run_detail', AsyncMock(return_value=None)):
            self.assertEqual(self.client.get('/debates/999').status_code, 404)

    def test_unconfigured_db_is_503_and_does_not_expose_connection(self):
        app.dependency_overrides.clear()
        app.state.pool = None
        response = self.client.get('/debates')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['detail'], 'Database is not configured or unavailable.')
