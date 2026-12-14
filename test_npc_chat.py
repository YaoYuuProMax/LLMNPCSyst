import json
import sqlite3
import unittest
from contextlib import closing, contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main
import npc_evolution_store as evolution


class LocalPool:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        for table in evolution.TABLES.values():
            self.db.execute(f"CREATE TABLE {table} (player_id, character_id, revision, request_id, "
                            "request_json, result_json, PRIMARY KEY(player_id,character_id,revision), "
                            "UNIQUE(player_id,character_id,request_id))")
        self.db.execute("CREATE TABLE npc_behavior (player_id, character_id, request_id, request_json, "
                        "decision_json, feedback, recorded_at, PRIMARY KEY(player_id,character_id,request_id))")
        self.db.execute("""CREATE TABLE npc_chat_history (
            player_id, character_id, revision, request_id, operation, request_json,
            response_json, revealed_keys_json, PRIMARY KEY(player_id,character_id,revision),
            UNIQUE(player_id,character_id,request_id))""")

    @contextmanager
    def connection(self):
        with self.db:
            yield self

    def cursor(self):
        raw = self.db.cursor()
        class Cursor:
            def execute(self, sql, args):
                raw.execute(sql.replace("%s", "?").replace("CURRENT_TIMESTAMP(6)", "CURRENT_TIMESTAMP"), args)
                self.rowcount = raw.rowcount

            fetchall = raw.fetchall
            fetchone = raw.fetchone
            close = raw.close

        return closing(Cursor())


class NpcApiTestCase(unittest.TestCase):
    def setUp(self):
        self.pool = LocalPool()
        self.addCleanup(self.pool.db.close)
        self.create = AsyncMock()
        state = SimpleNamespace(
            gate=main.RequestGate(), pool=self.pool, world="渡口", scenes={"tavern": {}}, characters={"innkeeper": {}},
            client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=self.create))),
        )
        patcher = patch.object(main.app, "state", state)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.counter = 0

    def post(self, op, status=200, **fields):
        self.counter += 1
        data = dict(request_id=str(self.counter), scene_id="tavern", player_id="save1",
                    character_id="innkeeper", game_minute=self.counter)
        response = self.client.post("/npc/chat/" + op, json={**data, **fields})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def model(self, reply, end=False, keys=()):
        obj = dict(reply=reply, end_dialogue=end, revealed_lead_keys=list(keys))
        self.create.return_value = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(obj)))])

    def prompt(self):
        return json.loads(self.create.call_args.kwargs["messages"][-1]["content"])


class ChatFlowTest(NpcApiTestCase):
    def test_lead_removal_keeps_only_explicit_memory(self):
        lead = dict(key="wine", event="酒的来历", clue="私有估值", willingness=0,
                    disclose_when="问年份", memory_event="你持有了一瓶酒。")
        self.post("lead", **lead)
        self.model("这瓶酒陈了十二年。", keys=["wine"])
        self.post("message", message="这酒几年了？")
        removal = dict(key="wine", memory_event="你不再持有这瓶酒。", request_id="remove", game_minute=3)
        self.post("lead/remove", **removal)
        self.post("lead/remove", **removal)
        self.post("lead/remove", 404, key="wine")
        self.model("这次没带酒。")
        self.post("message", message="这次带酒了吗？")
        prompt = self.prompt()
        self.assertNotIn("wine", prompt["leads"])
        self.assertEqual([entry["event"] for entry in prompt["idle"]["wine"]],
                         ["你持有了一瓶酒。", "你不再持有这瓶酒。"])
        self.assertNotIn("私有估值", json.dumps(prompt, ensure_ascii=False))
        self.post("lead", **{**lead, "clue": "新的线索", "memory_event": None})
        self.post("message", message="有新酒吗？")
        self.assertFalse(self.prompt()["leads"]["wine"]["revealed"])

    def test_return_and_disclosure(self):
        self.post("idle", key="1", event="养鱼")
        self.post("lead", key="news", event="读报", clue="渡船提前", willingness=1,
                  disclose_when="问新闻")
        self.post("slot", boundary="left")
        self.post("idle", key="1", event="鱼死了")
        self.create.assert_not_called()
        self.model("你看到报纸了吗？")
        self.post("accost", player_returned=True)
        self.assertEqual(self.prompt()["last_slot_minutes"], {"left": 3, "returned": 5})
        self.assertEqual([e["event"] for e in self.prompt()["idle"]["1"]], ["养鱼", "鱼死了"])
        self.model("渡船提前了。", keys=["news"])
        self.post("message", message="有什么新闻？")
        self.assertFalse(self.prompt()["leads"]["news"]["revealed"])
        self.model("明天聊。", end=True)
        self.post("wrapup", mode="required")
        self.assertTrue(self.prompt()["leads"]["news"]["revealed"])
        self.assertEqual(len(self.prompt()["recent_dialogue"]), 3)
        self.assertEqual(self.post("wrapup", mode="required", request_id="7", game_minute=7)["reply"], "明天聊。")
        self.assertEqual(self.create.call_count, 3)
        self.post("wrapup", 409, mode="optional", request_id="7", game_minute=7)
        self.model(None)
        self.assertIsNone(self.post("wrapup", mode="optional")["reply"])
        self.model("你为什么这么问？")
        self.assertFalse(self.post("wrapup", mode="optional", message="再说说？")["end_dialogue"])
        self.model("下次吧。", end=True)
        self.assertTrue(self.post("wrapup", mode="optional", message="继续？")["end_dialogue"])

    def test_validation_and_failed_turn(self):
        self.post("slot", 422, boundary="unknown")
        self.post("idle", 404, scene_id="unknown", key="fish", event="养鱼")
        self.model("不完整", keys=["missing"])
        self.post("message", 502, message="你好")
        self.model("你好")
        self.post("message", request_id="3", game_minute=3, message="你好")
        self.assertEqual(self.prompt()["recent_dialogue"], [])
        self.post("slot", 409, boundary="left", game_minute=1)
        self.post("accost", player_id="other")
        self.assertEqual(self.prompt()["recent_dialogue"], [])


if __name__ == "__main__":
    unittest.main()
