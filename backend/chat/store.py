import json

from fastapi import HTTPException
from pymysql.err import IntegrityError

from backend.memory import store as sessions
from backend.paths import SCHEMA_DIR

SCHEMA = SCHEMA_DIR / "002_npc_chat.sql"
SPEECH_OPERATIONS = {"message", "accost", "wrapup"}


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


def public_result(operation, response, revealed):
    # The journal already has an authoritative revealed_keys_json column.
    # Reconstruct the public response for both old and newly written records.
    if operation in SPEECH_OPERATIONS:
        return {**response, "revealed_lead_keys": list(dict.fromkeys(revealed))}
    return response


def previous_result(rows, operation, request, pool=None):
    for revision, saved_operation, payload, response, revealed in rows:
        if payload["request_id"] == request.request_id:
            incoming = request.model_dump()
            for field in ("memory_event", "session_id"):
                if field not in payload and incoming.get(field) is None:
                    incoming.pop(field, None)
            if saved_operation == operation and payload.get("session_id") == incoming.get("session_id") and (
                    payload.get("session_id") and "reply" not in response
                    and operation not in {"session_open", "session_close"}):
                player, npc = sessions.read_turn(pool, request, revision)
                if "message" in incoming:
                    payload = {**payload, "message": player}
                response = {**response, "reply": npc}
            if operation == saved_operation and incoming == payload:
                return public_result(operation, response, revealed)
            raise HTTPException(409, "request_id already used for a different request")
    return None


def append(pool, revision, operation, request, response, revealed, active_session=None):
    revealed = list(dict.fromkeys(revealed))
    session_id = getattr(request, "session_id", None)
    payload = request.model_dump()
    journal_response = response
    if session_id and operation not in {"session_open", "session_close"}:
        payload.pop("message", None)
        journal_response = {key: value for key, value in response.items() if key != "reply"}
    try:
        with pool.connection() as conn, conn.cursor() as cursor:
            if session_id:
                conn.begin()
            try:
                cursor.execute(
                    "INSERT INTO npc_chat_history "
                    "(player_id,character_id,revision,request_id,operation,request_json,"
                    "response_json,revealed_keys_json) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (request.player_id, request.character_id, revision, request.request_id,
                     operation, json.dumps(payload, ensure_ascii=False), json.dumps(journal_response, ensure_ascii=False),
                     json.dumps(revealed, ensure_ascii=False)),
                )
                if session_id:
                    sessions.write_turn(cursor, revision, operation, request, response, active_session)
                    conn.commit()
            except Exception:
                if session_id:
                    conn.rollback()
                raise
    except IntegrityError as exc:
        if exc.args[0] != 1062:
            raise
        cached = previous_result(history(pool, request), operation, request, pool)
        if cached is not None:
            return cached
        raise HTTPException(409, "Chat history changed; retry with the same request_id") from exc
    return public_result(operation, response, revealed)


def lead_status(pool, request):
    rows = history(pool, request)
    leads = conversation_context(rows)["leads"]
    return dict(revision=rows[-1][0] if rows else 0,
                leads={key: {"revealed": lead["revealed"]} for key, lead in leads.items()})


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
