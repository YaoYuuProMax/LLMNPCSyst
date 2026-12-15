import json
import unittest
from types import SimpleNamespace

from pydantic import ValidationError

from backend import main
from backend.world import CharacterCard, World, split_drafts
from tests.test_npc_chat import NpcApiTestCase


class WorldFlowTest(NpcApiTestCase):
    def test_inn_prompts(self):
        config = main.ROOT / "config" / "game1"
        state = main.app.state
        state.world = World.model_validate(main.read_config(config / "world.json"))
        state.stories = {}
        state.scenes = {"bargaining": main.read_config(config / "scenes" / "bargaining.json")}
        question = "旧渡口的铜铃在哪里？"
        for npc in ("bargain_host", "bargain_guest"):
            card = main.read_config(config / "characters" / f"{npc}.json")
            CharacterCard.model_validate(card).install(state, npc)
            ids = dict(character_id=npc, scene_id="bargaining")
            self.model("我想想。")
            self.post("message", **ids, message=question)
            chat = self.prompt()
            choice = SimpleNamespace(content='{"option_key":1,"reason":"想想"}')
            self.create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=choice)])
            response = self.client.post("/npc/behavior/choose", json=dict(
                **ids, player_id="save1", request_id="bell", description="接下来做什么？",
                options=[dict(key=1, description=question)]))
            self.assertEqual(response.status_code, 200, response.text)
            for prompt in (chat, self.prompt()):
                self.assertIn("石桩", "".join(prompt["world_knowledge"]))
                self.assertEqual("茶叶罐" in json.dumps(prompt, ensure_ascii=False), npc == "bargain_host")
                self.assertNotIn("known_by", str(prompt))
                self.assertNotIn("story", prompt["character"])
                self.assertNotIn("布鞋", str(prompt))
                self.assertEqual("父亲" in str(prompt.get("character_story")), npc == "bargain_host")


class WorldTest(unittest.TestCase):
    def test_long_import_stays_private(self):
        paragraph = "渡口起雾。" * 151 + "灯" * 650
        drafts = split_drafts("旧事\n\n" + paragraph)
        world = World(description="河港", knowledge=drafts)
        self.assertEqual("".join(item.text for item in world.knowledge), "旧事" + paragraph)
        self.assertEqual(world.retrieve("guest", "inn", "渡口"), [])

    def test_visibility_and_decay(self):
        entry = dict(id="a", text="渡口的灯", regions=["河岸"], decay=1)
        world = World(description="河港", character_tags={"local": ["河岸"]},
                      knowledge=[dict(entry, visibility="public"), dict(entry, id="b", text="渡口秘密")])
        self.assertEqual(world.retrieve("local", "inn", "渡口"), ["渡口的灯"])
        self.assertEqual(world.retrieve("guest", "inn", "渡口"), [])
        self.assertEqual(world.retrieve("local", "inn", "你好"), [])
        with self.assertRaises(ValidationError):
            World(description="河港", knowledge=[dict(entry, visibility="restricted")])
        with self.assertRaises(ValidationError):
            World(description="河港", knowledge=[entry, entry])
