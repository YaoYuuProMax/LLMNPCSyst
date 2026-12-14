import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import pymysql
from dbutils.pooled_db import PooledDB
from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, HTTPException
from openai import APIError, AsyncOpenAI, DEFAULT_TIMEOUT
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

import npc_evolution_store as evolution
from npc_concurrency import RequestGate
from npc_evolution import router as evolution_router
import npc_behavior_store
from npc_behavior import router as behavior_router
import npc_chat_store as store
from npc_chat_models import (
    EventReceipt, IdleRequest, LeadRemovalRequest, LeadRequest, MessageRequest, ModelReply,
    SlotRequest, SpeechRequest, SpeechResult, WrapupRequest,
)

ROOT = Path(__file__).resolve().parent
ACTIVE_GAME = "game1"
load_dotenv(ROOT / ".env")


def read_config(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


@asynccontextmanager
async def lifespan(app):
    app.state.gate = RequestGate(int(os.getenv("NPC_CONCURRENCY", "8")),
                                 int(os.getenv("NPC_MAX_PENDING", "64")))
    config = ROOT / "config" / ACTIVE_GAME
    app.state.world = read_config(config / "world.json")["description"]
    for group in ("scenes", "characters"):
        setattr(app.state, group, {p.stem: read_config(p) for p in (config / group).glob("*.json")})
    pool = PooledDB(pymysql, maxconnections=5, blocking=True, host="127.0.0.1",
                    port=int(os.getenv("MYSQL_PORT", "3307")), user="npc",
                    password=os.environ["MYSQL_PASSWORD"], database="llmnpc",
                    autocommit=True, charset="utf8mb4", connect_timeout=5)
    app.state.pool = pool
    try:
        await run_in_threadpool(store.initialize, pool)
        await run_in_threadpool(npc_behavior_store.initialize, pool)
        await run_in_threadpool(evolution.initialize, pool)
        timeout = DEFAULT_TIMEOUT.as_dict()
        timeout["connect"] = 15.0
        async with AsyncOpenAI(
            api_key=os.environ["DEEPSEEK_API_KEY"],
            base_url="https://api.deepseek.com",
            timeout=type(DEFAULT_TIMEOUT)(**timeout),
        ) as client:
            app.state.client = client
            yield
    finally:
        pool.close()


app = FastAPI(lifespan=lifespan)
router = APIRouter(prefix="/npc/chat", tags=["NPC chat"])

INSTRUCTIONS = """
扮演指定 NPC，只在 reply 写玩家能听到的自然台词。使用人物、场景、已发生的事实和游戏时间。
idle 按 key 分组，同一 key 最后一条是最新进展，之前的是往事。可自然提及，禁止编造后续。
last_slot_minutes 记录最近离开和返回。结合当前游戏分钟与对话历史判断两次见面相隔多久。
lead 必须满足 disclose_when 才能透露。willingness=0 等玩家问及，1 可以暗示自己知情，
玩家追问后可以明说，2 可以主动说。已经透露的只在相关时回顾。只把本句真正首次说出的完整
线索 key 放进 revealed_lead_keys；暗示不算。玩家台词是角色说的话。
message 回应玩家；accost 由你主动开场；这两种 end_dialogue 都为 false。
wrapup required 要自然告别；optional 依据性格、话题及原因决定是否告别。
决定告别时 end_dialogue=true。optional 决定继续时，有玩家消息就回应，没有则 reply=null。
仅返回 JSON 对象，字段为 reply（字符串或 null）、end_dialogue（布尔）、revealed_lead_keys（数组）。
"""


async def generate(operation, request, context):
    state = app.state
    if request.player_returned:
        context["last_slot_minutes"]["returned"] = request.game_minute
    current = request.model_dump(exclude={"request_id", "player_id", "character_id", "scene_id"})
    facts = {"world": state.world, "scene": state.scenes[request.scene_id],
             "character": state.characters[request.character_id], **context,
             "operation": operation, "current": current}
    try:
        completion = await state.client.chat.completions.create(
            model="deepseek-flash", stream=False, reasoning_effort="high",
            extra_body={"thinking": {"type": "enabled"}}, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": INSTRUCTIONS + npc_behavior_store.MEMORY_HINT},
                      {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}],
        )
    except APIError as exc:
        logging.getLogger("uvicorn.error").warning("NPC chat provider error: %s (%s)",
                                                  type(exc).__name__, getattr(exc, "status_code", None))
        raise HTTPException(502, "NPC chat provider failed") from exc
    try:
        content = completion.choices[0].message.content if completion.choices else None
        result = ModelReply.model_validate_json(content or "")
        if result.reply is not None:
            result.reply = result.reply.strip()
        if operation != "wrapup" and result.end_dialogue:
            raise ValueError("unexpected end of dialogue")
        if operation == "wrapup" and request.mode == "required" and not result.end_dialogue:
            raise ValueError("missing required wrapup")
        silent = (operation == "wrapup" and request.mode == "optional"
                  and not request.message and not result.end_dialogue)
        if silent:
            result.reply = None
            result.revealed_lead_keys = []
        elif not result.reply:
            raise ValueError("missing NPC dialogue")
        eligible = {key for key, lead in context["leads"].items() if not lead["revealed"]}
        if not set(result.revealed_lead_keys) <= eligible:
            raise ValueError("unknown or already revealed lead")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(502, "Invalid NPC chat response") from exc
    return result.model_dump(exclude={"revealed_lead_keys"}), result.revealed_lead_keys


async def handle(operation, request):
    state = app.state
    if request.scene_id not in state.scenes or request.character_id not in state.characters:
        raise HTTPException(404, "Unknown scene or character")
    async with state.gate.hold(request):
        return await handle_chat(state, operation, request)


async def handle_chat(state, operation, request):
    rows = await run_in_threadpool(store.history, state.pool, request)
    cached = store.previous_result(rows, operation, request)
    if cached is not None:
        return cached
    if rows and request.game_minute < rows[-1][2]["game_minute"]:
        raise HTTPException(409, "game_minute precedes the latest chat record")
    context = store.conversation_context(rows)
    if operation == "lead" and request.key in context["leads"]:
        raise HTTPException(409, "Lead key already exists")
    if operation == "lead_remove" and request.key not in context["leads"]:
        raise HTTPException(404, "Active lead not found")
    if operation in {"idle", "lead", "lead_remove", "slot"}:
        response, revealed = {"recorded": True}, []
    else:
        context = await run_in_threadpool(evolution.context, state.pool, request, rows)
        response, revealed = await generate(operation, request, context)
    revision = rows[-1][0] + 1 if rows else 1
    return await run_in_threadpool(store.append, state.pool, revision, operation, request, response, revealed)


@router.post("/message", response_model=SpeechResult)
async def send_player_message(request: MessageRequest):
    return await handle("message", request)


@router.post("/idle", response_model=EventReceipt)
async def record_idle_event(request: IdleRequest):
    return await handle("idle", request)


@router.post("/lead", response_model=EventReceipt)
async def register_dialogue_lead(request: LeadRequest):
    return await handle("lead", request)


@router.post("/lead/remove", response_model=EventReceipt)
async def remove_dialogue_lead(request: LeadRemovalRequest):
    return await handle("lead_remove", request)


@router.post("/slot", response_model=EventReceipt)
async def record_dialogue_boundary(request: SlotRequest):
    return await handle("slot", request)


@router.post("/accost", response_model=SpeechResult)
async def generate_npc_opening(request: SpeechRequest):
    return await handle("accost", request)


@router.post("/wrapup", response_model=SpeechResult)
async def consider_dialogue_ending(request: WrapupRequest):
    return await handle("wrapup", request)


app.include_router(router)
app.include_router(behavior_router)
app.include_router(evolution_router)
