import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import main


from tests.test_npc_chat import LocalPool


class BehaviorFlowTest(unittest.TestCase):
    def test_choose_execute_feedback(self):
        pool = LocalPool()
        self.addCleanup(pool.db.close)
        message = SimpleNamespace(content='{"option_key":"7","reason":"hungry"}')
        create = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=message)]))
        state = SimpleNamespace(gate=main.RequestGate(), pool=pool, characters={"npc": {}}, scenes={"inn": {}}, world="town",
                                client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
        game = TestClient(main.app)
        choose = "/npc/behavior/choose"
        feedback = "/npc/behavior/feedback"
        ids = dict(player_id="save", character_id="npc", request_id="meal")
        req = dict(**ids, scene_id="inn", description="Lunch?", options=[dict(key=7, description="Soup")])
        result = dict(**ids, feedback="Served")
        with patch.object(main.app, "state", state):
            self.assertEqual(game.post(feedback, json=result).status_code, 404)
            self.assertEqual(game.post(choose, json=dict(req, options=req["options"] * 2)).status_code, 422)
            self.assertEqual(game.post(choose, json=req).status_code, 502)
            message.content = json.dumps(dict(option_key=9, reason="hungry"))
            self.assertEqual(game.post(choose, json=req).status_code, 502)
            message.content = json.dumps(dict(option_key=7, reason="hungry"))
            for _ in range(2):
                self.assertEqual(game.post(choose, json=req).json(),
                                 dict(option_key=7, option="Soup", reason="hungry"))
            self.assertEqual(create.await_count, 3)
            self.assertEqual(game.post(choose, json=dict(req, description="Dinner?")).status_code, 409)
            for _ in range(2):
                self.assertEqual(game.post(feedback, json=result).json(), {"recorded": True})
            self.assertEqual(game.post(feedback, json=dict(result, feedback="Sold out")).status_code, 409)
