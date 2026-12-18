"""Local development UI. Run python -m studio.server [--offline]."""
import argparse
import hashlib
import json
import os
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from backend import main

GROUPS = ("world", "scenes", "characters")


class Edit(BaseModel):
    group: Literal["world", "scenes", "characters"]
    key: str
    version: Optional[str]
    data: dict


def target(config, group, key):
    if (not re.fullmatch(r"[\w-]{1,64}", key) or
            re.fullmatch(r"(?i:con|prn|aux|nul|com\d|lpt\d)", key)
            or (group == "world" and key != "world")):
        raise HTTPException(422, "无效 ID，请使用 1–64 个文字、数字、下划线或短横线")
    path = (config if group == "world" else config / group) / f"{key}.json"
    if path.resolve() != path.absolute():
        raise HTTPException(403, "请勿使用链接目录或文件")
    return path


def version(raw):
    return hashlib.sha256(raw).hexdigest()


def save(config, edit):
    path = target(config, edit.group, edit.key)
    required = ("name", "persona", "personality") if edit.group == "characters" else ("description",)
    for field in required:
        value = edit.data.get(field)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(422, f"{field} 不能为空")
    if "speech_example" in edit.data and not isinstance(edit.data["speech_example"], str):
        raise HTTPException(422, "台词示例应为文本")
    try:
        raw = (json.dumps(edit.data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    except ValueError:
        raise HTTPException(422, "配置包含无效字符或数字")
    # One event loop, one worker. No await between version check and replacement.
    if path.exists():
        if edit.version is None or version(path.read_bytes()) != edit.version:
            raise HTTPException(409, "ID 已存在或文件已被修改，请刷新后重试")
    elif edit.version is not None:
        raise HTTPException(409, "文件已移除，请刷新后重试")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_bytes(raw)
        if edit.version is None and os.name == "nt":
            temp.rename(path)
        elif edit.version is None:
            os.link(temp, path)
        else:
            temp.replace(path)
    except FileExistsError:
        raise HTTPException(409, "ID 已存在")
    finally:
        temp.unlink(missing_ok=True)
    return version(raw)


def create_app(game=None, offline=False):
    # Preserve the previous create_app(True) offline shorthand.
    if isinstance(game, bool):
        offline, game = game, None
    npc_app = main.create_app(game)
    config = npc_app.state.config_dir

    @asynccontextmanager
    async def lifespan(app):
        if offline:
            yield
        else:
            async with npc_app.router.lifespan_context(npc_app):
                yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.game = npc_app.state.game
    app.state.config_dir = config
    app.state.npc_app = npc_app

    @app.middleware("http")
    async def local(request: Request, call_next):
        if (request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
                or not request.client or request.client.host not in {"127.0.0.1", "::1"}
                or request.headers.get("origin", str(request.base_url).rstrip("/")) != str(request.base_url).rstrip("/")
                or request.headers.get("sec-fetch-site") == "cross-site"):
            return JSONResponse({"detail": "仅限本机同源访问"}, 403)
        if offline and request.url.path.startswith("/npc/"):
            return JSONResponse({"detail": "离线模式下无法调用 NPC 服务"}, 503)
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/studio/config")
    async def configs():
        items = []
        for group in GROUPS:
            keys = ["world"] if group == "world" else sorted(p.stem for p in (config / group).glob("*.json"))
            for key in keys:
                raw = target(config, group, key).read_bytes()
                items.append(dict(group=group, key=key, version=version(raw), data=json.loads(raw)))
        return dict(game=npc_app.state.game, offline=offline, items=items)

    @app.put("/studio/config")
    async def update(edit: Edit, request: Request):
        if request.headers.get("x-npc-studio") != "1":
            raise HTTPException(403, "请从工作台保存")
        try:
            if edit.group == "world":
                world = main.World.model_validate(edit.data)
            elif edit.group == "characters":
                card = main.CharacterCard.model_validate(edit.data)
        except ValidationError as exc:
            raise HTTPException(422, str(exc)) from exc
        revision = save(config, edit)
        if not offline:
            if edit.group == "world":
                npc_app.state.world = world
            elif edit.group == "characters":
                card.install(npc_app.state, edit.key)
            else:
                getattr(npc_app.state, edit.group)[edit.key] = edit.data
        return {"version": revision}

    app.mount("/studio", StaticFiles(directory=Path(__file__).resolve().parent / "static", html=True))
    app.mount("/", npc_app)
    return app


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--game", help="游戏配置目录名，默认读取 NPC_GAME（未设置时 game1）")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    try:
        app = create_app(args.game, offline=args.offline)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"NPC Studio [{app.state.game}]  http://127.0.0.1:{args.port}/studio/")
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False)


if __name__ == "__main__":
    run()

