import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import main
from tests.test_npc_chat import LocalPool


class GameFactoryTest(unittest.TestCase):
    def test_environment_default_explicit_override_and_validation(self):
        original = main.app.state.game
        with patch.dict(os.environ, {"NPC_GAME": "game2"}):
            self.assertEqual(main.create_app().state.game, "game2")
            self.assertEqual(main.create_app("game3").state.game, "game3")
        with patch.dict(os.environ):
            os.environ.pop("NPC_GAME", None)
            self.assertEqual(main.create_app().state.game, "game1")
        for invalid in ("../game1", "", "game1/world.json", "missing_game"):
            with self.subTest(game=invalid), self.assertRaises(ValueError):
                main.create_app(invalid)
        self.assertEqual(main.app.state.game, original)

    def prepare(self, game):
        app = main.create_app(game)
        state = app.state
        # Load the actual config, substituting an offline database/model.
        main.load_game_config(state)
        state.pool = LocalPool()
        self.addCleanup(state.pool.db.close)
        state.gate = main.RequestGate()
        state.summary_tasks = {}
        completion = AsyncMock(return_value=SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(
                content='{"reply":"你好","end_dialogue":false,"revealed_lead_keys":[]}')),
        ]))
        state.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
        client = TestClient(app)
        self.addCleanup(client.close)
        return client, completion

    def test_apps_use_their_own_config_and_route_state(self):
        first, first_llm = self.prepare("game1")
        second, second_llm = self.prepare("game2")
        self.assertIsNot(first.app, second.app)
        self.assertIsNot(first.app.state.characters, second.app.state.characters)
        common = dict(player_id="save", request_id="hello", game_minute=1)
        inn = dict(**common, character_id="innkeeper", scene_id="tavern")
        radio = dict(**common, character_id="operator", scene_id="radio_room")
        self.assertEqual(first.post("/npc/chat/accost", json=radio).status_code, 404)
        self.assertEqual(second.post("/npc/chat/accost", json=inn).status_code, 404)
        for client, payload, model in ((first, inn, first_llm), (second, radio, second_llm)):
            response = client.post("/npc/chat/accost", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            model.assert_awaited_once()
            facts = json.loads(model.call_args.kwargs["messages"][-1]["content"])
            expected = client.app.state.characters[payload["character_id"]]
            self.assertEqual(facts["character"]["name"], expected["name"])

        response = second.post("/npc/chat/idle/broadcast", json=dict(
            player_id="save", request_id="broadcast", game_minute=2,
            character_ids="all", scene_id="radio_room", key="snow", event="山脚下雪了。",
        ))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(set(response.json()["results"]), {"operator"})
        for client, payload in ((first, inn), (second, radio)):
            response = client.get("/npc/chat/lead/status", params={
                "player_id": "save", "character_id": payload["character_id"],
            })
            self.assertEqual(response.status_code, 200)
        self.assertEqual(first.app.state.pool.db.execute("SELECT COUNT(*) FROM npc_chat_history").fetchone(), (1,))
        self.assertEqual(second.app.state.pool.db.execute("SELECT COUNT(*) FROM npc_chat_history").fetchone(), (2,))


if __name__ == "__main__":
    unittest.main()
