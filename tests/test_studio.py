import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import server as studio


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for group in ("characters", "scenes"):
            (self.root / group).mkdir()
        (self.root / "world.json").write_text('{"description":"original"}')
        config = patch.object(studio, "CONFIG", self.root)
        config.start()
        self.addCleanup(config.stop)
        self.client = self.connect(True)

    def connect(self, offline):
        client = TestClient(studio.create_app(offline), base_url="http://127.0.0.1:8010",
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
        with patch.object(studio.main.app, "state", SimpleNamespace(characters={}, stories={})) as state:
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
        with patch.object(studio.main.app, "state", SimpleNamespace(characters={}, stories={})) as state:
            self.assertEqual(client.put("/studio/config", json=item).status_code, 200)
            self.assertEqual(state.characters["new"], item["data"])
            self.assertEqual(client.put("/studio/config", json=item).status_code, 409)
            self.assertEqual(client.post("/npc/chat/message", json={}).status_code, 422)
        self.assertEqual(json.loads((self.root / "characters/new.json").read_bytes()), item["data"])

