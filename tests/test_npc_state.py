import json
from types import SimpleNamespace

from backend import main
from tests.test_npc_chat import NpcApiTestCase


class StateTest(NpcApiTestCase):
    def setUp(self):
        super().setUp()
        main.app.state.stories = {}
        main.CharacterCard.model_validate({
            "personality": "慎重",
            "states": {
                "mood": {"label": "心情", "description": "数值越高越开朗", "min": 0, "max": 10,
                         "allow_llm_adjustment": True},
                "anger": {"label": "愤怒", "description": "数值越高越生气", "min": 0, "max": 10, "step": 2},
            },
        }).install(main.app.state, "innkeeper")
        self.target = {"player_id": "save1", "character_id": "innkeeper"}

    def set_state(self, status=200, **fields):
        response = self.client.post("/npc/state/set", json={**self.target, **fields})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def read_state(self, **fields):
        response = self.client.get("/npc/state", params={**self.target, **fields})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    @staticmethod
    def completion(**fields):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(fields)))])

    def test_partial_updates_and_context_switch(self):
        self.assertEqual(self.read_state(), dict(revision=0, enabled=True, values={}))
        self.set_state(values={"mood": 5})
        self.set_state(422, values={"anger": 3})
        self.set_state(422, values={"mood": True})
        self.set_state(422, values={"unknown": 1})
        updated = self.set_state(values={"anger": 0})
        self.assertEqual(updated, dict(revision=2, enabled=True, values={"mood": 5, "anger": 0}))
        self.assertEqual(self.read_state(player_id="other")["values"], {})
        self.model("你好")
        self.post("message", message="你好")
        self.assertEqual(self.prompt()["npc_state"]["mood"]["value"], 5)
        self.assertNotIn("states", self.prompt()["character"])
        self.post("accost", session_id="state-demo")
        self.assertEqual(self.prompt()["npc_state"]["mood"]["value"], 5)
        self.create.return_value = self.completion(option_key=1, reason="想聊一聊")
        choice = dict(**self.target, scene_id="tavern", description="要打招呼吗？",
                      options=[{"key": 1, "description": "打招呼"}])
        self.assertEqual(self.client.post("/npc/behavior/choose", json=dict(choice, request_id="first")).status_code, 200)
        self.assertEqual(self.prompt()["npc_state"]["anger"]["value"], 0)
        self.set_state(enabled=False)
        self.assertEqual(self.client.post("/npc/behavior/choose", json=dict(choice, request_id="second")).status_code, 200)
        self.assertNotIn("npc_state", self.prompt())
        self.model("早上好")
        self.post("message", message="早", session_id="state-demo")
        self.assertNotIn("npc_state", self.prompt())
        self.assertEqual(self.read_state()["values"], updated["values"])

    def test_two_stage_proposal_validation_and_revision(self):
        self.set_state(values={"mood": 5, "anger": 2})
        request = dict(**self.target, scene_id="tavern", event="玩家还清欠款")
        self.create.side_effect = [
            self.completion(assessment="她松了一口气。"), self.completion(deltas={"mood": 1}),
            self.completion(assessment="她大吃一惊。"), self.completion(deltas={"mood": 3}),
            self.completion(assessment="她很生气。"), self.completion(deltas={"anger": 2}),
        ]
        path = "/npc/state/adjust"
        proposal = self.client.post(path, json=request)
        self.assertEqual(proposal.status_code, 200, proposal.text)
        self.assertEqual(self.create.await_count, 2)
        result = proposal.json()
        self.assertEqual(result["changes"], {"mood": dict(before=5, delta=1, after=6)})
        self.assertEqual(self.read_state()["values"]["mood"], 5)
        self.assertEqual(self.prompt()["assessment"], result["assessment"])
        self.assertEqual(list(self.prompt()["adjustable_states"]), ["mood"])
        self.assertEqual(self.client.post(path, json=request).status_code, 502)
        self.assertEqual(self.client.post(path, json=request).status_code, 502)
        applied = self.set_state(base_revision=result["base_revision"], values={"mood": 6})
        self.assertEqual(applied["values"]["mood"], 6)
        self.set_state(409, base_revision=result["base_revision"], values={"mood": 6})
        self.assertEqual(self.read_state(), applied)
