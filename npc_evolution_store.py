import json
from pathlib import Path

from fastapi import HTTPException
from pymysql.err import IntegrityError

import npc_chat_store as chat
import npc_behavior_store as behavior

TABLES = {"compress": "npc_memory_summary", "personality": "npc_personality_change",
          "learn": "npc_experience"}


def initialize(pool):
    folder = Path(__file__).parent / "db"
    with pool.connection() as conn, conn.cursor() as cursor:
        for number, name in enumerate(TABLES.values(), 4):
            cursor.execute((folder / f"{number:03}_{name}.sql").read_text(encoding="utf-8"))


def records(pool, operation, request):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(f"SELECT request_json,result_json FROM {TABLES[operation]} "
                       "WHERE player_id=%s AND character_id=%s ORDER BY revision",
                       (request.player_id, request.character_id))
        return [(json.loads(payload), json.loads(result)) for payload, result in cursor.fetchall()]


def replay(rows, request):
    for payload, result in rows:
        if payload["request_id"] == request.request_id:
            if payload != request.model_dump():
                raise HTTPException(409, "request_id reused with different input")
            return result


def save(pool, operation, request, revision, result):
    try:
        with pool.connection() as conn, conn.cursor() as cursor:
            cursor.execute(f"INSERT INTO {TABLES[operation]} "
                           "(player_id,character_id,revision,request_id,request_json,result_json) "
                           "VALUES (%s,%s,%s,%s,%s,%s)",
                           (request.player_id, request.character_id, revision, request.request_id,
                            request.model_dump_json(), json.dumps(result, ensure_ascii=False)))
    except IntegrityError as exc:
        if exc.args[0] != 1062:
            raise
        cached = replay(records(pool, operation, request), request)
        if cached is not None:
            return cached
        raise HTTPException(409, "Evolution changed; retry with the same request_id") from exc
    return result


def lessons_from(rows):
    lessons = {}
    for _, result in rows:
        for lesson in result["lessons"]:
            lessons[lesson["id"]] = lesson
    return lessons


def summaries_from(rows):
    return [item for _, result in rows for item in result["summaries"]]


def context(pool, request, chat_rows=None):
    if chat_rows is None:
        chat_rows = chat.history(pool, request)
    last_revision = chat_rows[-1][0] if chat_rows else 0
    summaries = [item for item in summaries_from(records(pool, "compress", request))
                 if item["end_revision"] <= last_revision]
    covered = summaries[-1]["end_revision"] if summaries else 0
    facts = chat.conversation_context(chat_rows, covered)
    facts["memory_summaries"] = [item["summary"] for item in summaries]
    facts["personality_changes"] = [r["change"] for _, r in records(pool, "personality", request)
                                    if r["change"]]
    facts["experiences"] = [item["text"] for item in lessons_from(records(pool, "learn", request)).values()]
    facts["behavior_history"] = behavior.history(pool, request.player_id, request.character_id, recent=True)
    return facts
