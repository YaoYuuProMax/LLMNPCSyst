import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import server as studio
from tests.test_npc_chat import LocalPool


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.root = self.project / "config" / "test_game"
        for group in ("characters", "scenes"):
            (self.root / group).mkdir(parents=True)
        (self.root / "world.json").write_text('{"description":"original"}')
        config = patch.object(studio.main, "ROOT", self.project)
        config.start()
        self.addCleanup(config.stop)
        self.client = self.connect(True)

    def connect(self, offline, game="test_game"):
        app = studio.create_app(game, offline=offline)
        if not offline:
            # Load real configuration without starting the database or LLM.
            studio.main.load_game_config(app.state.npc_app.state)
        client = TestClient(app, base_url="http://127.0.0.1:8010",
                            client=("127.0.0.1", 1234), headers={"X-NPC-Studio": "1"})
        self.addCleanup(client.close)
        return client

    def test_offline(self):
        self.assertEqual(self.client.get("/studio/").status_code, 200)
        self.assertEqual(self.client.get("/studio/app.js").status_code, 200)
        self.assertEqual(self.client.post("/npc/chat/message").status_code, 503)
        self.assertEqual(self.client.get("/studio/config", headers={"Host": "other.example"}).status_code, 403)
        self.assertEqual(self.client.get("/studio/config", headers={"Origin": "https://other.example"}).status_code, 403)
        item = self.client.get("/studio/config").json()["items"][0]
        item["data"].update(description="更新", extra=[1])
        self.assertEqual(self.client.put("/studio/config", json=item).status_code, 200)
        self.assertEqual(self.client.put("/studio/config", json=item).status_code, 409)
        self.assertEqual(studio.main.read_config(self.root / "world.json"), item["data"])

    def test_story_update(self):
        client = self.connect(False)
        item = dict(group="characters", key="host", version=None,
                    data=dict(name="老板娘", persona="背景", personality="性格",
                              story=[dict(id="bell", text="摇铃")]))
        state = client.app.state.npc_app.state
        item["version"] = client.put("/studio/config", json=item).json()["version"]
        self.assertNotIn("story", state.characters["host"])
        item["data"]["story"] *= 2
        self.assertEqual(client.put("/studio/config", json=item).status_code, 422)
        self.assertEqual(len(state.stories["host"]), 1)
        del item["data"]["story"]
        self.assertEqual(client.put("/studio/config", json=item).status_code, 200)
        self.assertEqual(state.stories["host"], [])

    def test_create(self):
        item = dict(group="characters", key="../file", data={}, version=None)
        self.assertEqual(self.client.put("/studio/config", json=item).status_code, 422)
        item["key"] = "new"
        self.assertEqual(self.client.put("/studio/config", json=item).status_code, 422)
        item["data"] = dict(name="角色", persona="背景", personality="性格")
        client = self.connect(False)
        state = client.app.state.npc_app.state
        self.assertEqual(client.put("/studio/config", json=item).status_code, 200)
        self.assertEqual(state.characters["new"], item["data"])
        self.assertEqual(client.put("/studio/config", json=item).status_code, 409)
        self.assertEqual(client.post("/npc/chat/message", json={}).status_code, 422)
        scene = dict(group="scenes", key="room", version=None, data=dict(description="room"))
        self.assertEqual(client.put("/studio/config", json=scene).status_code, 200)
        state.pool = LocalPool()
        self.addCleanup(state.pool.db.close)
        state.gate = studio.main.RequestGate()
        # The mounted API must use the same instance that was just hot-reloaded.
        response = client.post("/npc/chat/idle", json=dict(
            player_id="save", character_id="new", scene_id="room",
            game_minute=1, request_id="event", key="test", event="test",
        ))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(state.pool.db.execute("SELECT COUNT(*) FROM npc_chat_history").fetchone(), (1,))
        self.assertEqual(json.loads((self.root / "characters/new.json").read_bytes()), item["data"])

    def test_game_selection_and_isolated_hot_reload(self):
        second_root = self.project / "config" / "second_game"
        for group in ("characters", "scenes"):
            (second_root / group).mkdir(parents=True)
        (second_root / "world.json").write_text('{"description":"second"}')

        first = self.connect(False)
        with patch.dict("os.environ", NPC_GAME="second_game"):
            second = self.connect(False, game=None)
        first_config = first.get("/studio/config").json()
        second_config = second.get("/studio/config").json()
        self.assertEqual(first_config["game"], "test_game")
        self.assertEqual(second_config["game"], "second_game")
        self.assertEqual(second_config["items"][0]["data"]["description"], "second")
        edit = second_config["items"][0]
        edit["data"]["description"] = "changed second"
        self.assertEqual(second.put("/studio/config", json=edit).status_code, 200)
        self.assertEqual(second.app.state.npc_app.state.world.description, "changed second")
        self.assertEqual(first.app.state.npc_app.state.world.description, "original")
        self.assertEqual(studio.main.read_config(self.root / "world.json")["description"], "original")
        self.assertEqual(studio.main.read_config(second_root / "world.json")["description"], "changed second")

