import json
from types import SimpleNamespace

from tests import test_npc_chat as chat_tests


class EvolutionTest(chat_tests.NpcApiTestCase):

    def evolve(self, operation, key, status=200, **extra):
        data = dict(player_id="save1", character_id="innkeeper", request_id=key, **extra)
        result = self.client.post("/npc/evolution/" + operation, json=data)
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def output(self, **fields):
        self.create.return_value = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(fields)))])

    def test_evolution_context(self):
        for i in range(30):
            self.post("idle", key="day", event=str(i))
        self.output(summary="An old debt.")
        result = self.evolve("compress", "batch")
        self.assertEqual(result["summaries"][0]["end_revision"], 10)
        self.assertEqual(self.evolve("compress", "batch"), result)
        self.assertEqual(self.evolve("compress", "again"), {"summaries": []})
        self.output(change="Cautious about credit.")
        self.evolve("personality", "event", event="Unpaid bill")
        self.evolve("personality", "event", 409, event="Different")
        self.assertEqual(len(self.prompt()["idle"]["day"]), 20)
        self.assertEqual(self.prompt()["memory_summaries"], ["An old debt."])
        ids = dict(player_id="save1", character_id="innkeeper")
        def decide(key):
            self.output(option_key=1, reason="Deposit first")
            req = dict(**ids, request_id=key, scene_id="tavern", description="Payment?",
                       options=[dict(key=1, description="Deposit")])
            self.assertEqual(self.client.post("/npc/behavior/choose", json=req).status_code, 200)
            self.assertEqual(self.prompt()["personality_changes"], ["Cautious about credit."])
        def feedback(key):
            self.assertEqual(self.client.post("/npc/behavior/feedback", json=dict(
                **ids, request_id=key, feedback="Paid")).status_code, 200)
        decide("first")
        self.assertEqual(self.evolve("learn", "pending")["processed_request_ids"], [])
        feedback("first")
        self.output(lessons=[dict(text="Take a deposit", source_request_ids=["first"], replace_id=None)])
        first = self.evolve("learn", "lesson")
        decide("second")
        self.assertEqual(self.prompt()["experiences"], ["Take a deposit"])
        feedback("second")
        self.output(lessons=[dict(text="Ask regulars for a small deposit", source_request_ids=["second"],
                                  replace_id=first["lessons"][0]["id"])])
        updated = self.evolve("learn", "revise")
        self.assertEqual(updated["lessons"][0]["source_request_ids"], ["first", "second"])
        self.assertEqual(self.evolve("learn", "revise"), updated)
        self.model("Hello")
        self.post("accost")
        self.assertEqual(self.prompt()["experiences"], ["Ask regulars for a small deposit"])
        self.post("accost", player_id="other")
        for key in ("experiences", "memory_summaries", "personality_changes", "behavior_history"):
            self.assertEqual(self.prompt()[key], [])
