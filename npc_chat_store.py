import json
from pathlib import Path

from fastapi import HTTPException
from pymysql.err import IntegrityError

SCHEMA = Path(__file__).resolve().parent / "db" / "002_npc_chat.sql"


def initialize(pool):
    # Docker's init directory only runs on a new volume.
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(SCHEMA.read_text(encoding="utf-8-sig"))


def history(pool, request):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT revision, operation, request_json, response_json, revealed_keys_json "
            "FROM npc_chat_history WHERE player_id=%s AND character_id=%s ORDER BY revision",
            (request.player_id, request.character_id),
        )
        return [(revision, operation, json.loads(payload), json.loads(response), json.loads(keys))
                for revision, operation, payload, response, keys in cursor.fetchall()]


def previous_result(rows, operation, request):
    for _, saved_operation, payload, response, _ in rows:
        if payload["request_id"] == request.request_id:
            incoming = request.model_dump()
            if operation in {"lead", "lead_remove"} and "memory_event" not in payload and incoming.get("memory_event") is None:
                incoming.pop("memory_event", None)
            if operation == saved_operation and incoming == payload:
                return response
            raise HTTPException(409, "request_id already used for a different request")
    return None


def append(pool, revision, operation, request, response, revealed):
    try:
        with pool.connection() as conn, conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO npc_chat_history "
                "(player_id,character_id,revision,request_id,operation,request_json,"
                "response_json,revealed_keys_json) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (request.player_id, request.character_id, revision, request.request_id,
                 operation, request.model_dump_json(), json.dumps(response, ensure_ascii=False),
                 json.dumps(revealed, ensure_ascii=False)),
            )
    except IntegrityError as exc:
        if exc.args[0] != 1062:
            raise
        cached = previous_result(history(pool, request), operation, request)
        if cached is not None:
            return cached
        raise HTTPException(409, "Chat history changed; retry with the same request_id") from exc
    return response


def conversation_context(rows, covered=0):
    idle = {}
    leads = {}
    slots = {}
    dialogue = []
    recent_start = rows[-20][0] if covered and len(rows) >= 20 else 0
    for revision, operation, payload, response, revealed in rows:
        minute = payload["game_minute"]
        event = payload.get("event") if operation == "idle" else payload.get("memory_event")
        if event is not None and revision > covered:
            idle.setdefault(payload["key"], []).append({
                "game_minute": minute, "event": event,
            })
        if operation == "lead":
            leads[payload["key"]] = {
                field: payload[field] for field in ("event", "clue", "willingness", "disclose_when")
            }
            leads[payload["key"]]["revealed"] = False
        elif operation == "lead_remove":
            leads.pop(payload["key"], None)
        if operation == "slot":
            slots[payload["boundary"]] = minute
        if payload.get("player_returned"):
            slots["returned"] = minute
        if revision >= recent_start and revision > covered and payload.get("message"):
            dialogue.append({"speaker": "player", "game_minute": minute, "text": payload["message"]})
        if revision >= recent_start and revision > covered and response.get("reply"):
            dialogue.append({"speaker": "npc", "game_minute": minute, "text": response["reply"]})
        for key in revealed:
            leads[key]["revealed"] = True
    return {"idle": idle, "leads": leads, "last_slot_minutes": slots, "recent_dialogue": dialogue if covered else dialogue[-20:]}
