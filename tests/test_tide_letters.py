import unittest

from fastapi.testclient import TestClient

from backend import main
from examples.tide_letters import tide_backend as tide
from tests.test_npc_chat import NpcApiTestCase


class ManuscriptTest(unittest.TestCase):
    def test_online_factory_uses_game3_without_mutating_default(self):
        default_game = main.app.state.game
        app = tide.create_app(False)
        self.assertIsNot(app, main.app)
        self.assertEqual(app.state.game, "game3")
        self.assertEqual(main.app.state.game, default_game)

    def test_long_sealed_paragraph(self):
        chunks = list(tide.entries("【密封】" + "这是一段密档。" * 250, False, {}))
        self.assertGreater(len(chunks), 2)
        for chunk in chunks:
            self.assertEqual(chunk["visibility"], "restricted")
            self.assertNotIn(tide.NPC, chunk["known_by"])
        with self.assertRaises(ValueError):
            list(tide.entries("【保密】不能意外公开", False, {}))

    def test_full_import(self):
        tags = main.read_config(tide.ASSETS / "tags.json")
        for key, path, field in [
            ("story", f"characters/{tide.NPC}.json", "story"),
            ("world", "world.json", "knowledge"),
        ]:
            source = (tide.ASSETS / f"{key}.txt").read_text(encoding="utf-8-sig")
            compiled = main.read_config(tide.ROOT / path)[field]
            self.assertEqual(list(tide.entries(source, key == "story", tags)), compiled)
            self.assertGreater(len(source), 5000 if key == "story" else 25000)

    def test_offline(self):
        with TestClient(tide.create_app(True)) as client:
            self.assertEqual(client.get("/").status_code, 404)
            preflight = client.options("/lookup", headers={
                "Origin": "http://127.0.0.1:8020",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            })
            self.assertEqual(preflight.headers["access-control-allow-origin"], "http://127.0.0.1:8020")
            self.assertTrue(client.get("/game").json()["offline"])
            for query, answer in [
                ("什么是返墨？", "旧字"),
                ("慢慢来号是谁取的名？", "冯秋圃的母亲"),
                ("柳月苔家的师父是谁？", "短腿黄狗"),
                ("小满面摊的海带结怎么打？", "鱼骨"),
                ("凹斗岛的借火日是哪天？", "第十天"),
                ("万岁青为什么只收左脚鞋？", "养蒜"),
                ("第四把铜饭勺藏在哪？", "空袖子"),
                ("青线有什么用？", "白班"),
                ("为什么讨厌桂花香？", "晕船"),
                ("靳梨送过你什么钟？", "迟到钟"),
                ("谁给你取的小名阿蛏？", "沈枣花"),
                ("杜半枝教你的第一课是什么？", "糊信封"),
                ("紫边信被你怎么处理了？", "第十四天"),
            ]:
                with self.subTest(query=query):
                    hits = client.post("/lookup", json={"message": query}).json()
                    self.assertIn(answer, str(hits))
                    self.assertTrue(all(len(group) <= 3 for group in hits.values()))


class TideChatTest(NpcApiTestCase):
    def test_chat_prompt_and_history(self):
        game = tide.create_app(True).state
        state = main.app.state
        state.world, state.scenes = game.world, game.scenes
        state.characters, state.stories = game.characters, game.stories
        ids = dict(character_id=tide.NPC, scene_id=tide.SCENE)
        self.model("当时我在雁汀。")
        self.post("message", **ids, message="白螺沉港的官报怎么写的？你那时在哪？")
        facts = self.prompt()
        self.assertIn("风暴", str(facts["world_knowledge"]))
        self.assertIn("红豆", str(facts["character_story"]))
        self.assertNotIn("story", facts["character"])
        self.post("message", **ids, message="铅字母版、纸月鲸和沉港有什么关系？")
        facts = self.prompt()
        self.assertIn("当时我在雁汀", str(facts["recent_dialogue"]))
        self.assertNotIn("琥珀钉", str(facts))
        self.assertNotIn("喷嚏", str(facts))
        self.post("message", **dict(ids, player_id="new"), message="你好")
        self.assertFalse(self.prompt()["recent_dialogue"])
