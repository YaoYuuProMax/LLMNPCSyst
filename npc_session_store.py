import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from fastapi import HTTPException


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
            cursor.execute((Path(__file__).parent / "db" / name).read_text(encoding="utf-8"))


def list_sessions(pool, request):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT session_id,scene_id,start_revision,start_minute,end_revision,end_minute,summary_json "
            "FROM npc_chat_session WHERE player_id=%s AND character_id=%s ORDER BY start_revision",
            (request.player_id, request.character_id),
        )
        return [Session(*row[:-1], json.loads(row[-1]) if row[-1] else None) for row in cursor.fetchall()]


def validate_session(sessions, operation, request):
    active = next((session for session in reversed(sessions) if session.end_revision is None), None)
    if active and active.session_id != request.session_id:
        raise HTTPException(409, "Close the active session before starting another")
    if active and active.scene_id != request.scene_id:
        raise HTTPException(409, "Use the same scene_id throughout a session")
    if active is None:
        if any(session.session_id == request.session_id for session in sessions):
            raise HTTPException(409, "Session is already closed")
        if operation == "session_close":
            raise HTTPException(404, "Unknown session")
    return active


def write_turn(cursor, revision, operation, request, response, active):
    key = (request.player_id, request.character_id, request.session_id)
    if active is None:
        cursor.execute(
            "INSERT INTO npc_chat_session (player_id,character_id,session_id,scene_id,start_revision,start_minute) "
            "VALUES (%s,%s,%s,%s,%s,%s)", (*key, request.scene_id, revision, request.game_minute),
        )
    if operation != "session_close":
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


def read_turn(pool, request, revision):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT player_text,npc_text FROM npc_chat_turn "
            "WHERE player_id=%s AND character_id=%s AND session_id=%s AND revision=%s",
            (request.player_id, request.character_id, request.session_id, revision),
        )
        return cursor.fetchone()


def transcript(pool, request, session, limit=None, *, revisions=None, with_revision=False):
    key = (request.player_id, request.character_id, session.session_id)
    query = ("SELECT revision,game_minute,player_text,npc_text FROM npc_chat_turn "
             "WHERE player_id=%s AND character_id=%s AND session_id=%s")
    if revisions:
        query += " AND revision IN (" + ",".join(["%s"] * len(revisions)) + ")"
        key += tuple(revisions)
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
