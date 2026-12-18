import json
from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException

from backend.paths import SCHEMA_DIR

SCHEMAS = ("007_npc_chat_session.sql", "008_npc_chat_turn.sql", "009_npc_memory_embedding.sql")


@dataclass
class Session:
    session_id: str
    scene_id: str
    start_revision: int
    start_minute: int
    end_revision: Optional[int]
    end_minute: Optional[int]
    summary: Optional[dict]

    def reference(self):
        return dict(session_id=self.session_id, scene_id=self.scene_id,
                    start_minute=self.start_minute, end_minute=self.end_minute,
                    summary=self.summary["summary"] if self.summary else None)


def initialize(pool):
    with pool.connection() as conn, conn.cursor() as cursor:
        for name in SCHEMAS:
            cursor.execute((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        # Existing Docker volumes have the pre-lifecycle version of table 007.
        # MySQL unique indexes allow multiple NULLs, so closed sessions do not
        # compete for the single active slot.
        cursor.execute("SHOW INDEX FROM npc_chat_session WHERE Key_name = 'uq_npc_active_session'")
        if cursor.fetchone() is None:
            cursor.execute(
                "ALTER TABLE npc_chat_session "
                "ADD COLUMN active_marker TINYINT GENERATED ALWAYS AS "
                "(IF(end_revision IS NULL, 1, NULL)) STORED, "
                "ADD UNIQUE KEY uq_npc_active_session (player_id,character_id,active_marker)"
            )


def list_sessions(pool, request, *, active_only=False):
    with pool.connection() as conn, conn.cursor() as cursor:
        condition = " AND end_revision IS NULL" if active_only else ""
        cursor.execute(
            "SELECT session_id,scene_id,start_revision,start_minute,end_revision,end_minute,summary_json "
            "FROM npc_chat_session WHERE player_id=%s AND character_id=%s" + condition + " ORDER BY start_revision",
            (request.player_id, request.character_id),
        )
        return [Session(*row[:-1], json.loads(row[-1]) if row[-1] else None) for row in cursor.fetchall()]


def validate_session(sessions, operation, request):
    active = next((session for session in reversed(sessions) if session.end_revision is None), None)
    target = next((session for session in sessions if session.session_id == request.session_id), None)
    if target and target.end_revision is not None:
        raise HTTPException(409, {"code": "session_closed", "session_id": target.session_id,
                                  "end_minute": target.end_minute})
    if active and active.session_id != request.session_id:
        raise HTTPException(409, {
            "code": "active_session_exists",
            "message": "Resume or close the active session before starting another",
            "session_id": active.session_id, "scene_id": active.scene_id,
        })
    if active and active.scene_id != request.scene_id:
        raise HTTPException(409, {"code": "session_scene_mismatch", "session_id": active.session_id,
                                  "scene_id": active.scene_id})
    if active is None:
        if operation == "session_close":
            raise HTTPException(404, "Unknown session")
    elif operation == "session_open":
        raise HTTPException(409, {"code": "session_already_open", "session_id": active.session_id,
                                  "scene_id": active.scene_id})
    return active


def active_snapshot(pool, request, include_dialogue=False):
    key = (request.player_id, request.character_id)
    # A single statement observes the active slot and latest committed clock
    # together, even if another request is in the middle of an LLM call.
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT s.session_id,s.scene_id,s.start_revision,s.start_minute,"
            "(SELECT MAX(t.game_minute) FROM npc_chat_turn t "
            "WHERE t.player_id=s.player_id AND t.character_id=s.character_id AND t.session_id=s.session_id),"
            "h.revision,h.request_json FROM (SELECT 1) AS anchor "
            "LEFT JOIN npc_chat_session s ON s.player_id=%s AND s.character_id=%s AND s.end_revision IS NULL "
            "LEFT JOIN npc_chat_history h ON h.player_id=%s AND h.character_id=%s AND h.revision="
            "(SELECT MAX(revision) FROM npc_chat_history WHERE player_id=%s AND character_id=%s)",
            (*key, *key, *key),
        )
        session_id, scene_id, start_revision, start_minute, last_turn, latest_revision, payload = cursor.fetchone()
    session = None
    if session_id is not None:
        session = dict(session_id=session_id, scene_id=scene_id, start_revision=start_revision,
                       start_minute=start_minute, last_turn_minute=last_turn, dialogue=None)
        if include_dialogue:
            session["dialogue"] = transcript(
                pool, request, Session(session_id, scene_id, start_revision, start_minute, None, None, None),
                limit=20, with_revision=True, through_revision=latest_revision,
            )
    return dict(active=session is not None, session=session, latest_revision=latest_revision or 0,
                latest_game_minute=json.loads(payload)["game_minute"] if payload else None)


def write_turn(cursor, revision, operation, request, response, active):
    key = (request.player_id, request.character_id, request.session_id)
    if active is None:
        cursor.execute(
            "INSERT INTO npc_chat_session (player_id,character_id,session_id,scene_id,start_revision,start_minute) "
            "VALUES (%s,%s,%s,%s,%s,%s)", (*key, request.scene_id, revision, request.game_minute),
        )
    if operation not in {"session_open", "session_close"}:
        cursor.execute(
            "INSERT INTO npc_chat_turn (player_id,character_id,session_id,revision,game_minute,player_text,npc_text) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (*key, revision, request.game_minute, getattr(request, "message", None), response["reply"]),
        )
    if operation == "session_close" or response.get("end_dialogue"):
        cursor.execute(
            "UPDATE npc_chat_session SET end_revision=%s,end_minute=%s "
            "WHERE player_id=%s AND character_id=%s AND session_id=%s AND end_revision IS NULL",
            (revision, request.game_minute, *key),
        )
        if cursor.rowcount != 1:
            raise HTTPException(409, "Session changed; query the active session and retry")


def read_turn(pool, request, revision):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT player_text,npc_text FROM npc_chat_turn "
            "WHERE player_id=%s AND character_id=%s AND session_id=%s AND revision=%s",
            (request.player_id, request.character_id, request.session_id, revision),
        )
        return cursor.fetchone()


def transcript(pool, request, session, limit=None, *, revisions=None, with_revision=False, through_revision=None):
    key = (request.player_id, request.character_id, session.session_id)
    query = ("SELECT revision,game_minute,player_text,npc_text FROM npc_chat_turn "
             "WHERE player_id=%s AND character_id=%s AND session_id=%s")
    if revisions:
        query += " AND revision IN (" + ",".join(["%s"] * len(revisions)) + ")"
        key += tuple(revisions)
    if through_revision is not None:
        query += " AND revision <= %s"
        key += (through_revision,)
    query += " ORDER BY revision"
    with pool.connection() as conn, conn.cursor() as cursor:
        if limit is None:
            cursor.execute(query, key)
            rows = cursor.fetchall()
        else:
            cursor.execute(query + " DESC LIMIT %s", (*key, limit))
            rows = reversed(cursor.fetchall())
        return [
            {**dict(game_minute=minute, speaker=speaker, text=text),
             **({"turn_revision": revision} if with_revision else {})}
            for revision, minute, player, npc in rows
            for speaker, text in (("player", player), ("npc", npc)) if text is not None
        ]


def personal_memories(sessions):
    memories = {}
    for session in sorted((s for s in sessions if s.summary), key=lambda s: s.end_revision):
        for update in session.summary["memory_updates"]:
            memories[update["id"]] = update
    return memories


def save_summary(pool, request, session, summary):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "UPDATE npc_chat_session SET summary_json=%s WHERE player_id=%s AND character_id=%s "
            "AND session_id=%s AND end_revision=%s AND summary_json IS NULL",
            (json.dumps(summary, ensure_ascii=False), request.player_id, request.character_id,
             session.session_id, session.end_revision),
        )
