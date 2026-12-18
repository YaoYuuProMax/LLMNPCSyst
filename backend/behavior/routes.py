import json
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from openai import APIError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from backend import npc_state
from backend.evolution import store as evolution
from backend.behavior import store as store
from backend.world import world_context

router = APIRouter(prefix="/npc/behavior", tags=["NPC behavior"])
Identifier = Annotated[str, Field(min_length=1, max_length=64)]
Text = Annotated[str, Field(min_length=1, max_length=4000)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Interaction(Payload):
    player_id: Identifier
    character_id: Identifier
    request_id: Identifier


class Option(Payload):
    key: int
    description: Text


class DecisionRequest(Interaction):
    scene_id: Identifier
    description: Text
    options: list[Option] = Field(min_length=1)

    @field_validator("options")
    @classmethod
    def unique_keys(cls, options):
        if len({option.key for option in options}) != len(options):
            raise ValueError("Option keys must be unique")
        return options


class Choice(Payload):
    option_key: int
    reason: Text


class Behavior(Choice):
    option: Text


class Feedback(Interaction):
    feedback: Text


class Receipt(Payload):
    recorded: Literal[True]


class HistoryEntry(Payload):
    request: DecisionRequest
    behavior: Behavior
    feedback: Optional[Text]


@router.get("/history", response_model=list[HistoryEntry])
def history(player_id: str, character_id: str, http: Request):
    return store.history(http.app.state.pool, player_id, character_id)


@router.post("/choose", response_model=Behavior)
async def choose(request: DecisionRequest, http: Request):
    state = http.app.state
    if request.scene_id not in state.scenes or request.character_id not in state.characters:
        raise HTTPException(404, "Unknown scene or character")
    async with state.gate.hold(request):
        return await decide(state, request)


async def decide(state, request):
    cached = await run_in_threadpool(store.lookup, state.pool, request)
    if cached is not None:
        return cached
    memory = await run_in_threadpool(evolution.context, state.pool, request)
    query = "\n".join([request.description, *(option.description for option in request.options)])
    facts = dict(**memory, **world_context(state, request, query), description=request.description,
                 options=[option.model_dump() for option in request.options])
    facts.update(await run_in_threadpool(npc_state.prompt_context, state, request))
    instructions = ("扮演指定角色，从给定选项中选一个。只返回 JSON 对象，"
                    "option_key 是所选选项的整数 key，reason 用一句话说明角色为什么这样选。" + store.MEMORY_HINT)
    if "npc_state" in facts:
        instructions += npc_state.PROMPT_HINT
    try:
        completion = await state.client.chat.completions.create(
            model="deepseek-flash", response_format={"type": "json_object"},
            reasoning_effort="high", extra_body={"thinking": {"type": "enabled"}},
            messages=[{"role": "system", "content": instructions},
                      {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}])
    except APIError as exc:
        raise HTTPException(502, "NPC behavior provider failed") from exc
    try:
        content = completion.choices[0].message.content if completion.choices else None
        choice = Choice.model_validate_json(content or "")
        description = {option.key: option.description for option in request.options}[choice.option_key]
    except (ValueError, KeyError) as exc:
        raise HTTPException(502, "Invalid NPC behavior choice") from exc
    decision = Behavior(**choice.model_dump(), option=description)
    return await run_in_threadpool(store.save, state.pool, request, decision)


@router.post("/feedback", response_model=Receipt)
async def feedback(request: Feedback, http: Request):
    state = http.app.state
    async with state.gate.hold(request):
        return await run_in_threadpool(store.record_feedback, state.pool, request)
