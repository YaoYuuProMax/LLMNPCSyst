import asyncio
import json
import sqlite3
import unittest
from contextlib import closing, contextmanager
from threading import RLock
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from backend import main
from backend.evolution import store as evolution


class LocalPool:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.lock = RLock()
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
        self.db.execute("""CREATE TABLE npc_chat_session (
            player_id, character_id, session_id, scene_id, start_revision, start_minute,
            end_revision, end_minute, summary_json, PRIMARY KEY(player_id,character_id,session_id))""")
        self.db.execute("""CREATE UNIQUE INDEX uq_npc_active_session
            ON npc_chat_session(player_id,character_id) WHERE end_revision IS NULL""")
        self.db.execute("""CREATE TABLE npc_chat_turn (
            player_id, character_id, session_id, revision, game_minute, player_text, npc_text,
            PRIMARY KEY(player_id,character_id,session_id,revision))""")
        self.db.execute("""CREATE TABLE npc_memory_embedding (
            player_id, character_id, embedding_key, vector_json,
            PRIMARY KEY(player_id,character_id,embedding_key))""")
        self.db.execute("""CREATE TABLE npc_state (
            player_id, character_id, revision, enabled, values_json,
            PRIMARY KEY(player_id,character_id))""")

    @contextmanager
    def connection(self):
        with self.lock, self.db:
            yield self

    def begin(self):
        self.db.execute("BEGIN")

    def commit(self):
        self.db.commit()

    def rollback(self):
        self.db.rollback()

    def cursor(self):
        raw = self.db.cursor()
        class Cursor:
            def execute(self, sql, args):
                sql = sql.replace("INSERT IGNORE", "INSERT OR IGNORE")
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
            summary_tasks={},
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
    def test_staged_reply_and_retry(self):
        self.post("lead", game_minute=0, key="flood_year", event="记得水灾", clue="五年前",
                  willingness=1, disclose_when="问水灾年份")
        self.model("那是五年前的事了。", keys=["flood_year"])
        final = self.create.return_value
        prelude = "容我想想，那是几时的事来着……"
        decision = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content=json.dumps(dict(decision="recall", prelude=prelude))))])
        self.create.side_effect = [decision, final]
        payload = dict(request_id="staged", player_id="save1", character_id="innkeeper",
                       scene_id="tavern", game_minute=1, message="上次大水是哪一年？")
        path = "/npc/chat/message/stream"
        response = self.client.post(path, json=payload)
        self.assertEqual(response.headers["content-type"], "application/x-ndjson")
        phase, result = map(json.loads, response.text.splitlines())
        self.assertEqual(phase, dict(type="decision", decision="recall", prelude=prelude))
        self.assertEqual(self.prompt()["spoken_prelude"], prelude)
        self.assertEqual(result, dict(type="result", result=dict(
            reply="那是五年前的事了。", end_dialogue=False, revealed_lead_keys=["flood_year"])))
        self.assertEqual(json.loads(self.client.post(path, json=payload).text), result)
        self.assertEqual(self.client.post("/npc/chat/message", json=payload).json(), result["result"])
        self.assertEqual(self.create.await_count, 2)
        self.assertEqual(self.pool.db.execute("SELECT COUNT(*) FROM npc_chat_history").fetchone(), (2,))

    def test_invalid_pause_decision_falls_back_to_direct_reply(self):
        self.model("早啊。")
        self.create.side_effect = [
            SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content='{"decision":"think","prelude":null}'))]),
            self.create.return_value,
        ]
        response = self.client.post("/npc/chat/message/stream", json=dict(
            request_id="staged", player_id="save1", character_id="innkeeper",
            scene_id="tavern", game_minute=1, message="早上好。"))
        phase, result = map(json.loads, response.text.splitlines())
        self.assertEqual(phase, dict(type="decision", decision="reply", prelude=None))
        self.assertEqual(result["result"]["reply"], "早啊。")
        self.assertNotIn("spoken_prelude", self.prompt())

    def test_lead_removal_keeps_only_explicit_memory(self):
        lead = dict(key="wine", event="酒的来历", clue="私有估值", willingness=0,
                    disclose_when="问年份", memory_event="你持有了一瓶酒。")
        self.post("lead", **lead)
        self.model("这瓶酒陈了十二年。", keys=["wine"])
        self.assertEqual(self.post("message", message="这酒几年了？")["revealed_lead_keys"], ["wine"])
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

    def test_lead_status_snapshot_and_replayed_disclosures(self):
        def snapshot(player="save1"):
            response = self.client.get("/npc/chat/lead/status", params={
                "player_id": player, "character_id": "innkeeper",
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
            return response.json()

        self.assertEqual(snapshot(), {"revision": 0, "leads": {}})
        lead = dict(key="wine", event="带酒", clue="十二年陈酿", willingness=2, disclose_when="随时")
        self.post("lead", **lead)
        self.post("lead", **{**lead, "key": "news", "clue": "渡船提前"})
        self.assertEqual(snapshot()["leads"], {"wine": {"revealed": False}, "news": {"revealed": False}})
        self.assertEqual(snapshot("other")["leads"], {})
        self.create.assert_not_called()
        self.model("陈酿十二年。", keys=["wine", "wine"])
        opening = dict(session_id="talk", request_id="talk-1", game_minute=3)
        result = self.post("accost", **opening)
        self.assertEqual(result["revealed_lead_keys"], ["wine"])
        self.assertEqual(self.post("accost", **opening), result)
        self.assertEqual(self.create.await_count, 1)
        self.assertEqual(snapshot(), {"revision": 3, "leads": {
            "wine": {"revealed": True}, "news": {"revealed": False},
        }})
        # Invalid/already revealed keys cannot mutate the persisted state.
        self.model("还记得那酒吗？", keys=["wine"])
        self.post("accost", 502, session_id="talk")
        self.assertEqual(snapshot()["revision"], 3)
        self.model("渡船提前了，再见。", end=True, keys=["news"])
        with patch.object(main.sessions, "schedule_summary"):
            result = self.post("wrapup", mode="required", session_id="talk")
            self.assertEqual(result["revealed_lead_keys"], ["news"])
        self.assertEqual(snapshot()["leads"], {"wine": {"revealed": True}, "news": {"revealed": True}})
        self.post("lead/remove", key="wine")
        self.assertNotIn("wine", snapshot()["leads"])
        self.post("lead", **lead)
        self.assertEqual(snapshot()["leads"]["wine"], {"revealed": False})
        # Retrying the original turn returns its original delta, not today's status.
        self.assertEqual(self.post("accost", **opening)["revealed_lead_keys"], ["wine"])
        self.assertEqual(snapshot()["leads"]["wine"], {"revealed": False})


class BroadcastFlowTest(NpcApiTestCase):
    def setUp(self):
        super().setUp()
        main.app.state.characters.update(guest={}, guard={})

    def broadcast(self, character_ids, *, status=200, **fields):
        payload = dict(request_id="broadcast-1", player_id="save1", scene_id="tavern",
                       game_minute=10, key="fire", event="厨房着火了。", character_ids=character_ids)
        response = self.client.post("/npc/chat/idle/broadcast", json={**payload, **fields})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def history(self, character_id, player_id="save1"):
        return main.store.history(self.pool, SimpleNamespace(player_id=player_id, character_id=character_id))

    def test_selected_recipients_and_retry(self):
        targets = ["innkeeper", "guest", "guest"]
        expected = dict(recorded=True, results={
            target: dict(recorded=True, status=200, detail=None) for target in ("innkeeper", "guest")
        })
        self.assertEqual(self.broadcast(targets), expected)
        self.assertEqual(self.broadcast(targets), expected)
        for target in expected["results"]:
            record, = self.history(target)
            self.assertEqual(record[1], "idle")
            self.assertEqual(record[2]["request_id"], "broadcast-1")
            self.assertEqual(main.store.conversation_context([record])["idle"]["fire"],
                             [{"game_minute": 10, "event": "厨房着火了。"}])
        self.assertEqual(self.history("guard"), [])
        self.assertEqual(self.history("guest", player_id="other"), [])
        conflict = self.broadcast(targets, event="不同的新事件")
        self.assertFalse(conflict["recorded"])
        self.assertEqual(conflict["results"]["guest"]["status"], 409)
        self.assertEqual(len(self.history("guest")), 1)
        self.create.assert_not_called()

    def test_partial_failure_then_retry(self):
        real_handle = main.handle

        async def intermittent(state, operation, request):
            if request.character_id == "guest":
                raise main.HTTPException(503, "NPC service busy")
            return await real_handle(state, operation, request)

        with patch.object(main, "handle", side_effect=intermittent):
            first = self.broadcast(["innkeeper", "guest"])
        self.assertFalse(first["recorded"])
        self.assertTrue(first["results"]["innkeeper"]["recorded"])
        self.assertEqual(first["results"]["guest"]["status"], 503)
        self.assertEqual(self.history("guest"), [])
        second = self.broadcast(["innkeeper", "guest"])
        self.assertTrue(second["recorded"])
        self.assertEqual(len(self.history("innkeeper")), 1)
        self.assertEqual(len(self.history("guest")), 1)
        self.create.assert_not_called()

    def test_all_recipients_respect_gate_and_validation(self):
        main.app.state.gate = main.RequestGate(concurrency=1, max_pending=1)
        self.broadcast([], status=422)
        self.broadcast([" "], status=422)
        self.broadcast("all", status=404, scene_id="unknown")
        result = self.broadcast("all")
        self.assertTrue(result["recorded"])
        self.assertEqual(set(result["results"]), {"innkeeper", "guest", "guard"})
        self.assertEqual(main.app.state.gate.pending, 0)
        for target in result["results"]:
            self.assertEqual(len(self.history(target)), 1)
        partial = self.broadcast(["innkeeper", "missing"], request_id="broadcast-2", game_minute=11)
        self.assertFalse(partial["recorded"])
        self.assertEqual(partial["results"]["missing"]["status"], 404)
        self.assertTrue(partial["results"]["innkeeper"]["recorded"])
        self.assertEqual(self.history("missing"), [])
        self.create.assert_not_called()


class SessionFlowTest(NpcApiTestCase):
    def active(self, **fields):
        response = self.client.get("/npc/chat/session/active", params={
            "player_id": "save1", "character_id": "innkeeper", **fields,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_explicit_open_recover_and_close_orphan(self):
        self.assertEqual(self.active(), dict(active=False, session=None, latest_revision=0, latest_game_minute=None))
        opening = dict(session_id="orphan", request_id="open", game_minute=12)
        self.post("session/open", **opening)
        self.post("session/open", **opening)
        self.assertEqual(self.active(include_dialogue=True)["session"], dict(
            session_id="orphan", scene_id="tavern", start_revision=1, start_minute=12,
            last_turn_minute=None, dialogue=[],
        ))
        self.create.assert_not_called()
        self.model("你好。")
        self.post("accost", session_id="orphan", game_minute=13)
        self.post("idle", key="rain", event="下雨了。", game_minute=18)
        main.app.state.gate = main.RequestGate()
        snapshot = self.active(include_dialogue=True)
        self.assertEqual(snapshot["latest_revision"], 3)
        self.assertEqual(snapshot["latest_game_minute"], 18)
        self.assertEqual(snapshot["session"]["last_turn_minute"], 13)
        self.assertEqual(snapshot["session"]["dialogue"], [
            {"speaker": "npc", "text": "你好。", "game_minute": 13, "turn_revision": 2},
        ])
        self.assertFalse(self.active(player_id="other")["active"])
        conflict = self.post("session/open", 409, session_id="replacement", game_minute=18)
        self.assertEqual(conflict["detail"]["code"], "active_session_exists")
        self.assertEqual(conflict["detail"]["session_id"], "orphan")
        self.post("accost", 409, game_minute=18)
        self.post("session/close", 409, session_id="replacement", game_minute=18)
        closing = dict(session_id="orphan", request_id="close", game_minute=snapshot["latest_game_minute"])
        with patch.object(main.sessions, "schedule_summary") as schedule:
            self.post("session/close", **closing)
            self.assertFalse(self.active()["active"])
            self.post("session/open", session_id="replacement", game_minute=19)
            self.post("session/close", **closing)
            self.post("session/close", 409, session_id="orphan", game_minute=19)
            self.assertEqual(self.active()["session"]["session_id"], "replacement")
            self.assertGreaterEqual(schedule.call_count, 2)
        self.assertEqual(self.create.await_count, 1)
        self.assertEqual(self.pool.db.execute("SELECT COUNT(*) FROM npc_chat_turn").fetchone(), (1,))
        self.assertEqual(self.pool.db.execute(
            "SELECT end_minute FROM npc_chat_session WHERE session_id='orphan'").fetchone(), (18,))
        self.post("session/open", 409, session_id="orphan", game_minute=19)

    def test_empty_open_and_close_needs_no_model_summary(self):
        with patch.object(main.sessions, "schedule_summary"):
            self.post("session/open", session_id="empty")
            self.post("session/close", session_id="empty")
        target = SimpleNamespace(player_id="save1", character_id="innkeeper")
        asyncio.run(main.sessions.summarize_pending(main.app.state, target))
        summary, = self.pool.db.execute("SELECT summary_json FROM npc_chat_session").fetchone()
        self.assertEqual(json.loads(summary)["memory_updates"], [])
        self.assertEqual(json.loads(summary)["retrieval_memories"], [])
        self.create.assert_not_called()

    def test_active_query_validation(self):
        for fields, status in [
            ({"player_id": " ", "character_id": "innkeeper"}, 422),
            ({"player_id": "save1", "character_id": "missing"}, 404),
            ({"character_id": "innkeeper"}, 422),
        ]:
            response = self.client.get("/npc/chat/session/active", params=fields)
            self.assertEqual(response.status_code, status, response.text)

    def test_pending_summary_recall_and_current_state(self):
        asyncio.run(self.exercise_sessions())

    async def exercise_sessions(self):
        main.app.state.summary_slots = asyncio.Semaphore(2)
        summary_started = asyncio.Event()
        finish_summary = asyncio.Event()
        old_quote = "我只说过这酒酿了十二年。"
        questions = {}

        async def model(**kwargs):
            instruction, prompt = [item["content"] for item in kwargs["messages"]]
            facts = json.loads(prompt)
            if "memory_updates 数组" in instruction:
                if facts["session"]["session_id"] == "first":
                    self.assertEqual(len(facts["dialogue"]), 50)
                    summary_started.set()
                    await finish_summary.wait()
                    result = {"summary": "玩家问过酒龄。老板娘承诺以后先说明报价是否含酒。",
                              "memory_updates": [{"text": "报价时先说明是否含酒。", "replace_id": None}],
                              "retrieval_memories": [
                                  {"text": "老板娘曾说这瓶酒陈酿了十二年。", "kind": "past_event",
                                   "entities": ["酒", "酒龄", "年份"], "source_turns": [facts["dialogue"][0]["turn_revision"]]},
                                  {"text": "编造的绝版苹果。", "kind": "past_event",
                                   "entities": ["苹果"], "source_turns": [9999]},
                              ]}
                else:
                    self.assertEqual(facts["existing_memories"][0]["source_session_ids"], ["first"])
                    result = {"summary": "玩家回顾了酒龄，并要求以后也说明酒的年份。",
                              "memory_updates": [{"text": "报价时先说明是否含酒，有酒时注明年份。",
                                                  "replace_id": facts["existing_memories"][0]["id"]}]}
            elif "候选会话元数据" in instruction:
                if facts["message"] == "昨天你说这酒多少年？":
                    self.assertEqual(facts["candidates"][0]["session_id"], "first")
                    self.assertNotIn(old_quote, prompt)
                    result = {"decision": "recall", "session_id": "first", "prelude": "让我回想一下……"}
                elif facts["message"] == "上次你答应我什么？":
                    result = {"decision": "clarify", "session_id": None, "prelude": None}
                elif facts["message"] in ("这瓶酒的年份呢？", "你说酒龄的原话是什么？"):
                    hit = next(item for item in facts["memory_candidates"] if item["kind"] == "past_event")
                    if "原话" in facts["message"]:
                        result = {"decision": "recall", "session_id": "first", "prelude": "让我回想一下……",
                                  "memory_ids": [hit["id"]]}
                    else:
                        result = {"decision": "reply", "session_id": None, "prelude": None,
                                  "memory_ids": [hit["id"], "invented-id"]}
                else:
                    result = {"decision": "reply", "session_id": None, "prelude": None}
            else:
                current = facts["current"]
                key = current.get("message", "")
                questions.setdefault(key, []).append(facts)
                if current["session_id"] == "first":
                    reply = old_quote
                elif facts.get("recall_needs_clarification"):
                    reply = "您指的是哪一次？"
                elif "recalled_session" in facts:
                    reply = "那时我说十二年。现在已经喝完了。"
                else:
                    reply = "眼下有什么事？"
                result = {"reply": reply, "end_dialogue": facts["operation"] == "wrapup",
                          "revealed_lead_keys": []}
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])

        self.create.side_effect = model
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
            async def post(op, minute, *, status=200, **fields):
                self.counter += 1
                request = dict(player_id="save1", character_id="innkeeper", scene_id="tavern",
                               request_id=str(self.counter), game_minute=minute, **fields)
                response = await client.post("/npc/chat/" + op, json=request)
                self.assertEqual(response.status_code, status, response.text)
                if op.endswith("/stream"):
                    return list(map(json.loads, response.text.splitlines()))
                return response.json()

            await post("lead", 0, key="wine", event="带了酒。", clue="十二年陈酿。", willingness=1,
                       disclose_when="问酒龄")
            for minute in range(1, 26):
                await post("message", minute, session_id="first", message=f"原话 {minute}")
            await post("slot", 26, boundary="left")
            await post("message", 26, status=409, session_id="different", message="旧会话还开着。")
            await post("session/close", 27, session_id="first")
            await asyncio.wait_for(summary_started.wait(), timeout=2)
            await post("lead/remove", 1440, key="wine", memory_event="你不再持有这瓶酒。")
            await post("idle", 1441, key="drank", event="谈崩后，客人喝光了酒。")
            await post("message", 1442, session_id="second", message="今天好吗？")
            pending = questions["今天好吗？"][-1]
            self.assertEqual(pending["past_timeline"][-1]["status"], "pending_summary")
            self.assertEqual(pending["current_session"]["dialogue"], [])
            self.assertNotIn(old_quote, json.dumps(pending, ensure_ascii=False))
            self.assertEqual(pending["current_situation"]["events"][-1]["event"], "谈崩后，客人喝光了酒。")
            self.assertEqual(pending["current_situation"]["leads"], {})
            finish_summary.set()
            await asyncio.wait_for(
                asyncio.gather(*(task for task, _ in main.app.state.summary_tasks.values())), timeout=2,
            )
            phase, result = await post("message/stream", 1443, session_id="second", message="昨天你说这酒多少年？")
            self.assertEqual(phase, dict(type="decision", decision="recall", prelude="让我回想一下……"))
            self.assertEqual(result["result"]["reply"], "那时我说十二年。现在已经喝完了。")
            recalled = questions["昨天你说这酒多少年？"][-1]
            self.assertEqual(len(recalled["recalled_session"]["dialogue"]), 50)
            self.assertEqual(recalled["recalled_session"]["dialogue"][1]["text"], old_quote)
            self.assertEqual(recalled["recalled_session"]["dialogue"][1]["speaker"], "npc")
            self.assertEqual(recalled["recalled_session"]["scene_id"], "tavern")
            self.assertEqual(recalled["current_situation"]["leads"], {})
            self.assertEqual(recalled["personal_memories"][0]["source_session_ids"], ["first"])
            await post("message", 1444, session_id="second", message="上次你答应我什么？")
            self.assertTrue(questions["上次你答应我什么？"][-1]["recall_needs_clarification"])
            await post("message", 1445, session_id="second", message="我今天买了苹果。")
            next_prompt = questions["我今天买了苹果。"][-1]
            self.assertNotIn("recalled_session", next_prompt)
            self.assertNotIn(old_quote, json.dumps(next_prompt, ensure_ascii=False))
            self.assertNotIn("让我回想一下", json.dumps(next_prompt, ensure_ascii=False))
            self.assertNotIn("retrieved_memories", next_prompt)
            self.assertNotIn("编造的绝版苹果", json.dumps(next_prompt, ensure_ascii=False))
            phase, _ = await post("message/stream", 1445, session_id="second", message="这瓶酒的年份呢？")
            self.assertEqual(phase, dict(type="decision", decision="reply", prelude=None))
            content = questions["这瓶酒的年份呢？"][-1]
            evidence, = content["retrieved_memories"]
            self.assertEqual(evidence["text"], "老板娘曾说这瓶酒陈酿了十二年。")
            self.assertNotIn("recalled_session", content)
            self.assertEqual(content["current_situation"]["leads"], {})
            phase, _ = await post("message/stream", 1445, session_id="second", message="你说酒龄的原话是什么？")
            self.assertEqual(phase["decision"], "recall")
            exact = questions["你说酒龄的原话是什么？"][-1]["recalled_session"]["dialogue"]
            self.assertEqual([line["text"] for line in exact], ["原话 1", old_quote])
            journal = main.store.history(self.pool, SimpleNamespace(player_id="save1", character_id="innkeeper"))
            self.assertNotIn(old_quote, json.dumps(journal, ensure_ascii=False))
            self.assertEqual(len([row for row in journal if row[2].get("session_id") == "first"]), 26)
            await post("message", 1446, session_id="second", message="以后报价时也请告诉我酒的年份。")
            await post("session/close", 1447, session_id="second")
            await asyncio.wait_for(
                asyncio.gather(*(task for task, _ in main.app.state.summary_tasks.values())), timeout=2,
            )
            await post("message", 1448, session_id="third", message="又见面了。")
            memory, = questions["又见面了。"][-1]["personal_memories"]
            self.assertEqual(memory["id"], recalled["personal_memories"][0]["id"])
            self.assertEqual(memory["source_session_ids"], ["first", "second"])

    def test_confirmed_wrapup_closes_once_and_replays_original_reply(self):
        self.model("改日见。", end=True)
        with patch.object(main.sessions, "schedule_summary"):
            payload = dict(session_id="night", request_id="bye", game_minute=3, mode="required")
            self.assertEqual(self.post("wrapup", **payload)["reply"], "改日见。")
            self.assertEqual(self.post("wrapup", **payload)["reply"], "改日见。")
            self.post("wrapup", 409, **{**payload, "mode": "optional"})
            self.post("message", 409, session_id="night", message="等等")
        self.assertEqual(self.create.await_count, 1)
        row = self.pool.db.execute("SELECT start_minute,end_minute FROM npc_chat_session").fetchone()
        self.assertEqual(row, (3, 3))
        self.assertEqual(self.pool.db.execute("SELECT COUNT(*) FROM npc_chat_turn").fetchone(), (1,))

    def test_vector_index_recalls_synonyms_and_reuses_cached_evidence(self):
        async def exercise():
            state = main.app.state

            async def embed(**kwargs):
                return SimpleNamespace(data=[
                    SimpleNamespace(index=index, embedding=[1.0, 0.0])
                    for index, _ in enumerate(kwargs["input"])
                ])

            create = AsyncMock(side_effect=embed)
            state.embedding_client = SimpleNamespace(embeddings=SimpleNamespace(create=create))
            state.embedding_namespace = "test/model"
            state.embedding_model = "model"
            session = main.session_store.Session("older", "tavern", 1, 1, 2, 2, {
                "summary": "商量过付款。",
                "memory_updates": [],
                "retrieval_memories": [{"text": "掌柜同意赊欠。", "kind": "promise",
                                        "entities": [], "source_turns": [1]}],
            })
            request = SimpleNamespace(player_id="save1", character_id="innkeeper", message="明日再付")
            first = await main.memory_retrieval.search(state, request, [session])
            second = await main.memory_retrieval.search(state, request, [session])
            self.assertEqual([entry["text"] for entry in first], ["掌柜同意赊欠。"])
            self.assertEqual(second, first)
            self.assertEqual(create.await_args_list[0].kwargs["input"], ["明日再付", "掌柜同意赊欠。"])
            self.assertEqual(create.await_args_list[1].kwargs["input"], ["明日再付"])
            create.side_effect = ValueError("Invalid embedding response")
            request.message = "还能赊欠吗"
            fallback = await main.memory_retrieval.search(state, request, [session])
            self.assertEqual([entry["id"] for entry in fallback], [first[0]["id"]])

        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
