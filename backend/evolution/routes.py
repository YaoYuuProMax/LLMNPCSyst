import json
from typing import Annotated, Optional

from fastapi import APIRouter, HTTPException, Request
from openai import APIError
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from backend.behavior import store as behavior
from backend.chat import store as chat
from backend.evolution import store as store
from backend.behavior.routes import Identifier, Interaction, Payload, Text

router = APIRouter(prefix="/npc/evolution", tags=["NPC evolution"])
ShortText = Annotated[str, Field(min_length=1, max_length=600)]


class Event(Interaction):
    event: Text


class Summary(Payload):
    summary: ShortText


class Segment(Summary):
    start_revision: int
    end_revision: int


class Compression(Payload):
    summaries: list[Segment]


class Personality(Payload):
    change: Optional[ShortText]


class Lesson(Payload):
    text: ShortText
    source_request_ids: list[Identifier] = Field(min_length=1)


class Candidate(Lesson):
    replace_id: Optional[str]


class Candidates(Payload):
    lessons: list[Candidate]


class SavedLesson(Lesson):
    id: str


class Learning(Payload):
    processed_request_ids: list[Identifier]
    lessons: list[SavedLesson]


async def ask(state, instruction, facts, model):
    try:
        response = await state.client.chat.completions.create(
            model="deepseek-flash", response_format={"type": "json_object"},
            messages=[{"role": "system", "content": instruction + " 使用中文，返回 JSON。"},
                      {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}])
    except APIError as exc:
        raise HTTPException(502, "NPC evolution provider failed") from exc
    try:
        content = response.choices[0].message.content if response.choices else None
        return model.model_validate_json(content or "")
    except ValueError as exc:
        raise HTTPException(502, "Invalid NPC evolution response") from exc


async def compress(state, request, previous):
    rows = await run_in_threadpool(chat.history, state.pool, request)
    summaries = store.summaries_from(previous)
    covered = summaries[-1]["end_revision"] if summaries else 0
    pending = [row for row in rows[:-20] if row[0] > covered and not row[2].get("session_id")]
    segments = []
    for index in range(0, len(pending) - 9, 10):
        batch = pending[index:index + 10]
        # Lead registration includes undisclosed plot material. Its exact state is supplied separately.
        events = [{"operation": op, "game_minute": payload["game_minute"],
                   "message": payload.get("message"), "reply": response.get("reply"),
                   "event": payload.get("event") if op == "idle" else payload.get("memory_event"),
                   "boundary": payload.get("boundary")}
                  for _, op, payload, response, _ in batch]
        result = await ask(state, "将这些记录压成一条简短记忆。保留人物、已发生的事实、约定和未解决事项。"
                           "输出字段 summary。", events, Summary)
        segments.append(dict(start_revision=batch[0][0], end_revision=batch[-1][0], summary=result.summary))
    return {"summaries": segments}


async def personality(state, request, previous):
    facts = await run_in_threadpool(store.context, state.pool, request)
    facts.update(event=request.event, character=state.characters[request.character_id])
    result = await ask(state, "结合角色经历判断本次事件是否产生持久的性格变化。"
                       "字段 change 为 null 或一句包含事件和具体表现的描述。", facts, Personality)
    return result.model_dump()


async def learn(state, request, previous):
    used = {key for _, result in previous for key in result["processed_request_ids"]}
    memory = await run_in_threadpool(behavior.history, state.pool, request.player_id, request.character_id)
    pending = [entry for entry in memory if entry["feedback"] is not None
               and entry["request"]["request_id"] not in used]
    ids = [entry["request"]["request_id"] for entry in pending]
    saved = []
    if pending:
        existing = store.lessons_from(previous)
        result = await ask(state, "从实际反馈提炼有适用条件的经验，证据不足可返回空列表。输出 lessons 数组。"
                           "每项含 text、source_request_ids（本批证据的请求编号）、replace_id"
                           "（修订已有经验时填其 id，新增填 null）。",
                           dict(existing=list(existing.values()), behaviors=pending,
                                character=state.characters[request.character_id]), Candidates)
        replaced = set()
        for index, lesson in enumerate(result.lessons):
            if not set(lesson.source_request_ids) <= set(ids):
                raise HTTPException(502, "Unknown lesson evidence")
            key = lesson.replace_id
            evidence = lesson.source_request_ids
            if key is not None:
                if key not in existing or key in replaced:
                    raise HTTPException(502, "Invalid lesson revision")
                replaced.add(key)
                evidence = existing[key]["source_request_ids"] + evidence
            else:
                key = f"{request.request_id}:{index}"
            saved.append(dict(id=key, text=lesson.text, source_request_ids=list(dict.fromkeys(evidence))))
    return dict(processed_request_ids=ids, lessons=saved)


async def run(operation, worker, request, http):
    state = http.app.state
    if request.character_id not in state.characters:
        raise HTTPException(404, "Unknown character")
    async with state.gate.hold(request):
        return await apply_evolution(state, operation, worker, request)


async def apply_evolution(state, operation, worker, request):
    previous = await run_in_threadpool(store.records, state.pool, operation, request)
    cached = store.replay(previous, request)
    if cached is not None:
        return cached
    result = await worker(state, request, previous)
    return await run_in_threadpool(store.save, state.pool, operation, request, len(previous) + 1, result)


@router.post("/compress", response_model=Compression)
async def compress_memory(request: Interaction, http: Request):
    return await run("compress", compress, request, http)


@router.post("/personality", response_model=Personality)
async def evolve_personality(request: Event, http: Request):
    return await run("personality", personality, request, http)


@router.post("/learn", response_model=Learning)
async def learn_strategy(request: Interaction, http: Request):
    return await run("learn", learn, request, http)
