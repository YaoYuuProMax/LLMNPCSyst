"""《退潮来信》后端启动器，复用 main.app，并添加本机调试接口。"""
import argparse
import json
import os
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend import main
from backend.world import CharacterCard, World, split_drafts, world_context

ROOT = main.ROOT / "config" / "game3"
ASSETS = Path(__file__).resolve().parent
NPC = "shen_yanqiu"
SCENE = "night_window"
ACCESS = {"【局内】": [NPC], "【密封】": ["archive_only"], "【草稿】": []}


def entries(source, story, tags):
    # Apply access before splitting so long sealed paragraphs stay sealed.
    for line, raw in enumerate(source.splitlines(), 1):
        paragraph = raw.strip()
        marker = next((key for key in ACCESS if paragraph.startswith(key)), None)
        if paragraph.startswith("【") and not marker:
            raise ValueError(f"第 {line} 行的可见性标记无法识别")
        if story and marker and marker != "【草稿】":
            raise ValueError("个人回忆只支持本人可知或草稿")
        for part, draft in enumerate(split_drafts(paragraph[len(marker or ""):]), 1):
            text = draft["text"]
            item = dict(id=f"{'story' if story else 'world'}_{line}_{part}", text=text,
                        visibility="self" if story else "public", decay=0.12 if story else 0.3)
            if marker:
                readers = ACCESS[marker]
                if readers:
                    item.update(visibility="restricted", known_by=readers)
                else:
                    item["visibility"] = "draft"
            for field, words in tags.items():
                labels = [word for word in words.split() if word in text]
                if labels:
                    item[field] = labels
            yield item


def build():
    tags = main.read_config(ASSETS / "tags.json")
    world = dict(description="盐历一百零七年，群岛以船和书信相连。纸蘸真海水后，退潮时能复现上一次墨迹，仅一次。此地是首府雁汀。",
                 character_tags={NPC: ["白螺岛", "退信局", "沉港"]}, scene_tags={SCENE: ["夜窗", "干沙盆"]})
    card = dict(name="沈砚秋", persona="三十四岁，白螺岛出身，雁汀退信局夜班拆信员。个人回忆里的我就是你。",
                personality="慢热，心细，有点干巴巴的幽默。说短句，偶尔拿手边东西打比方。熟悉的事说细节，传闻要说明出处，不知道就直说。别把访客的猜测当作亲历。绝不泄露他人信件和局内暗号。私事可以迟疑，别一见面就交代身世。",
                speech_example="雨小了？那倒不急着走。这屋檐漏的，偏偏是没下雨的时候。")
    for key, data, path, model in [
        ("world", world, ROOT / "world.json", World),
        ("story", card, ROOT / "characters" / f"{NPC}.json", CharacterCard),
    ]:
        source = (ASSETS / f"{key}.txt").read_text(encoding="utf-8-sig")
        items = list(entries(source, key == "story", tags))
        data["story" if key == "story" else "knowledge"] = items
        model.model_validate(data)
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(key, len(source), len(items))


class Query(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


def create_app(offline, frontend_port=8020):
    if offline:
        app = FastAPI()
        state = app.state
        state.world = World.model_validate(main.read_config(ROOT / "world.json"))
        state.scenes = {SCENE: main.read_config(ROOT / "scenes" / f"{SCENE}.json")}
        state.characters, state.stories = {}, {}
        CharacterCard.model_validate(main.read_config(ROOT / "characters" / f"{NPC}.json")).install(state, NPC)
    else:
        main.ACTIVE_GAME = "game3"
        app = main.app

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[f"http://127.0.0.1:{frontend_port}"],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.get("/game")
    def info():
        return dict(offline=offline, character_id=NPC, scene_id=SCENE,
                    world=len(app.state.world.knowledge), story=len(app.state.stories[NPC]))

    @app.post("/lookup")
    def lookup(query: Query):
        ids = SimpleNamespace(character_id=NPC, scene_id=SCENE)
        facts = world_context(app.state, ids, query.message.strip())
        return {key: facts.get(key, []) for key in ("world_knowledge", "character_story")}

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="只测检索，不调用模型或数据库")
    mode.add_argument("--build", action="store_true", help="从整篇原稿重新生成世界和角色 JSON")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, default=8020)
    args = parser.parse_args()
    if args.build:
        build()
    else:
        if not args.offline and not os.getenv("DEEPSEEK_API_KEY"):
            parser.error("当前终端没有 DEEPSEEK_API_KEY。请重新打开终端，或用 --offline 测试检索。")
        uvicorn.run(create_app(args.offline, args.frontend_port), host="127.0.0.1", port=args.port)
