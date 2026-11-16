import json
import pymysql
from pathlib import Path

from fastapi import HTTPException
from pymysql.err import IntegrityError


def initialize(pool):
    schema = Path(__file__).parent / "db" / "003_npc_behavior.sql"
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(schema.read_text(encoding="utf-8-sig"))
        cursor.execute("SHOW COLUMNS FROM npc_behavior LIKE 'recorded_at'")
        if not cursor.fetchone():
            try:
                cursor.execute("ALTER TABLE npc_behavior ADD recorded_at DATETIME(6) NULL")
            except pymysql.err.OperationalError as exc:
                if exc.args[0] != 1060:
                    raise


def identity(request):
    return request.player_id, request.character_id, request.request_id


WHERE_ID = " WHERE player_id=%s AND character_id=%s AND request_id=%s"


def history(pool, player_id, character_id, recent=False):
    with pool.connection() as conn, conn.cursor() as cursor:
        order = "recorded_at DESC, request_id DESC LIMIT 10" if recent else "request_id"
        cursor.execute("SELECT request_json, decision_json, feedback FROM npc_behavior "
                       "WHERE player_id=%s AND character_id=%s ORDER BY " + order,
                       (player_id, character_id))
        return [{"request": json.loads(request), "behavior": json.loads(decision), "feedback": feedback}
                for request, decision, feedback in cursor.fetchall()]


MEMORY_HINT = ("behavior_history 保存角色以前的选择。feedback 是游戏报告的实际结果；"
               "如果为 null，只知道角色做了选择，不能推断动作已成功。记录按请求编号排列，不代表时间顺序。")


def lookup(pool, request):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT request_json, decision_json FROM npc_behavior" + WHERE_ID, identity(request))
        row = cursor.fetchone()
    if row is None:
        return None
    if json.loads(row[0]) != request.model_dump():
        raise HTTPException(409, "request_id already used for a different decision")
    return json.loads(row[1])


def save(pool, request, decision):
    try:
        with pool.connection() as conn, conn.cursor() as cursor:
            cursor.execute("INSERT INTO npc_behavior (player_id,character_id,request_id,request_json,decision_json,recorded_at) "
                           "VALUES (%s,%s,%s,%s,%s,CURRENT_TIMESTAMP(6))", (*identity(request), request.model_dump_json(),
                                                       decision.model_dump_json()))
    except IntegrityError as exc:
        if exc.args[0] != 1062:
            raise
        return lookup(pool, request)
    return decision


def record_feedback(pool, request):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute("UPDATE npc_behavior SET feedback=%s" + WHERE_ID + " AND feedback IS NULL",
                       (request.feedback, *identity(request)))
        if not cursor.rowcount:
            cursor.execute("SELECT feedback FROM npc_behavior" + WHERE_ID, identity(request))
            row = cursor.fetchone()
            if row is None:
                raise HTTPException(404, "Unknown behavior request")
            if row[0] != request.feedback:
                raise HTTPException(409, "Different feedback already recorded")
    return {"recorded": True}
