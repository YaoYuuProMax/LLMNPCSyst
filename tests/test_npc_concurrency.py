import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from backend import main
from backend.concurrency import RequestGate
from tests.test_npc_chat import LocalPool


class ConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_capacity_and_cancelled_waiters(self):
        gate = RequestGate(concurrency=2, max_pending=4)
        a, b, c = [SimpleNamespace(player_id=i, character_id="npc") for i in "abc"]

        async def enter(request):
            async with gate.hold(request):
                return True

        async with gate.hold(a):
            same = asyncio.create_task(enter(a))
            await asyncio.sleep(0)
            async with gate.hold(b):
                other = asyncio.create_task(enter(c))
                await asyncio.sleep(0)
                self.assertFalse(same.done())
                self.assertFalse(other.done())
                with self.assertRaises(HTTPException) as caught:
                    await enter(c)
                self.assertEqual(caught.exception.status_code, 503)
                for task in (same, other):
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
        self.assertTrue(await enter(a))
        self.assertEqual(gate.conversations, {})
        self.assertEqual(gate.pending, 0)

    async def test_overlapping_message_retry(self):
        pool = LocalPool()
        self.addCleanup(pool.db.close)
        state = SimpleNamespace(pool=pool, scenes={"inn": {}}, characters={"npc": {}},
                                gate=RequestGate())
        entered, release = asyncio.Event(), asyncio.Event()

        async def generate(*args):
            entered.set()
            await release.wait()
            return {"reply": "Hello", "end_dialogue": False}, []

        payload = dict(player_id="save", character_id="npc", scene_id="inn",
                       request_id="one", game_minute=1, message="Hi")
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main.app, "state", state), patch.object(main, "generate", side_effect=generate) as model:
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                async def post():
                    return await client.post("/npc/chat/message", json=payload)

                first = asyncio.create_task(post())
                await asyncio.wait_for(entered.wait(), 3)
                retry = asyncio.create_task(post())
                await asyncio.sleep(0)
                self.assertEqual(state.gate.pending, 2)
                release.set()
                responses = await asyncio.wait_for(asyncio.gather(first, retry), 3)
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(responses[0].json(), responses[1].json())
        model.assert_awaited_once()
        self.assertEqual(pool.db.execute("SELECT COUNT(*) FROM npc_chat_history").fetchone(), (1,))

    async def test_competing_session_opens(self):
        pool = LocalPool()
        self.addCleanup(pool.db.close)
        state = SimpleNamespace(pool=pool, scenes={"inn": {}}, characters={"npc": {}},
                                gate=RequestGate(), summary_tasks={})
        payload = dict(player_id="save", character_id="npc", scene_id="inn", game_minute=1)
        with patch.object(main.app, "state", state):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                async def open_session(session_id):
                    return await client.post("/npc/chat/session/open", json={
                        **payload, "request_id": session_id, "session_id": session_id,
                    })

                a, b = await asyncio.gather(open_session("a"), open_session("b"))
                self.assertEqual(sorted([a.status_code, b.status_code]), [200, 409])
                result = await client.get("/npc/chat/session/active",
                                          params={"player_id": "save", "character_id": "npc"})
        winner = "a" if a.status_code == 200 else "b"
        self.assertEqual(result.json()["session"]["session_id"], winner)
        self.assertEqual(pool.db.execute(
            "SELECT COUNT(*) FROM npc_chat_session WHERE end_revision IS NULL").fetchone(), (1,))
        self.assertEqual(pool.db.execute("SELECT COUNT(*) FROM npc_chat_history").fetchone(), (1,))
