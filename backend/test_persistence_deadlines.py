import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from db import debates

class DeadlinesTest(unittest.TestCase):
    def test_start_and_finish_bound_both_acquisition_and_sql(self):
        async def hang(*args, **kwargs):
            await asyncio.Event().wait()
        async def scenario():
            for phase in ('acquire', 'sql'):
                conn = AsyncMock()
                conn.transaction = lambda: AsyncMock()
                if phase == 'sql':
                    conn.fetchval.side_effect = hang
                    conn.execute.side_effect = hang
                acquire = AsyncMock()
                acquire.__aenter__.side_effect = hang if phase == 'acquire' else None
                acquire.__aenter__.return_value = conn
                pool = SimpleNamespace(acquire=lambda: acquire)
                with patch.object(debates, 'WRITE_TIMEOUT', .01):
                    self.assertIsNone(await asyncio.wait_for(debates.start_run(pool, 'q', 1, []), .2))
                    self.assertFalse(await asyncio.wait_for(debates.finish_run(pool, 1, 'completed'), .2))
        asyncio.run(scenario())
