import asyncio
import hashlib
import json
import logging
import math
import re
import unicodedata

from openai import APIError
from pymysql import MySQLError
from starlette.concurrency import run_in_threadpool

from backend.memory import store as store


CANDIDATE_LIMIT = 6
VECTOR_LIMIT = 160
WORD_PATTERN = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
logger = logging.getLogger("uvicorn.error")


def records(sessions):
    closed = {session.session_id: session for session in sessions if session.summary}
    for session in closed.values():
        summary = session.summary
        entries = summary.get("retrieval_memories")
        if entries is None:
            entries = [dict(text=summary["summary"], kind="session_summary", entities=[], source_turns=[])]
        for index, entry in enumerate(entries):
            yield dict(**entry, id=f"session:{session.session_id}:{index}", session_id=session.session_id,
                       scene_id=session.scene_id, game_minute=session.end_minute)
    for memory in store.personal_memories(closed.values()).values():
        session = closed[memory["source_session_ids"][-1]]
        yield dict(id=f"personal:{memory['id']}", text=memory["text"], kind="personal_memory",
                   session_id=session.session_id, scene_id=session.scene_id, game_minute=session.end_minute,
                   source_session_ids=memory["source_session_ids"], entities=[], source_turns=[])


def normalized(value):
    return unicodedata.normalize("NFKC", value).casefold()


def terms(value):
    output = set()
    for token in WORD_PATTERN.findall(normalized(value)):
        if token.isascii():
            output.add(token)
        else:
            output.update(token[index:index + 2] for index in range(len(token) - 1))
    return output


def lexical_score(query, query_terms, item):
    entry_terms = terms(item["text"] + " " + " ".join(item["entities"]))
    common = query_terms & entry_terms
    overlap = len(common) / math.sqrt(len(query_terms) * len(entry_terms)) if common else 0
    named = any(len(entity) >= 2 and normalized(entity) in query for entity in item["entities"])
    return max(overlap, 0.42 if named else 0)


def cache_key(namespace, value):
    return hashlib.sha256(f"{namespace}\n{value}".encode()).hexdigest()


def cached_vectors(pool, request, keys):
    if not keys:
        return {}
    sql = ("SELECT embedding_key,vector_json FROM npc_memory_embedding "
           "WHERE player_id=%s AND character_id=%s AND embedding_key IN ("
           + ",".join(["%s"] * len(keys)) + ")")
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(sql, (request.player_id, request.character_id, *keys))
        return {key: json.loads(vector) for key, vector in cursor.fetchall()}


def save_vectors(pool, request, vectors):
    with pool.connection() as conn, conn.cursor() as cursor:
        for key, vector in vectors.items():
            cursor.execute(
                "INSERT IGNORE INTO npc_memory_embedding (player_id,character_id,embedding_key,vector_json) "
                "VALUES (%s,%s,%s,%s)",
                (request.player_id, request.character_id, key, json.dumps(vector, allow_nan=False)),
            )


async def embed(state, values):
    response = await state.embedding_client.embeddings.create(
        model=state.embedding_model, input=values, encoding_format="float",
    )
    ordered = sorted(response.data, key=lambda item: item.index)
    if [item.index for item in ordered] != list(range(len(values))):
        raise ValueError("Unexpected NPC embedding response")
    vectors = [item.embedding for item in ordered]
    dimension = len(vectors[0])
    if not dimension or any(len(vector) != dimension or not all(math.isfinite(x) for x in vector)
                            for vector in vectors):
        raise ValueError("Invalid NPC embedding vector")
    return vectors


async def vectors_for(state, request, items, query=None):
    keys = {cache_key(state.embedding_namespace, item["text"]): item["text"] for item in items}
    vectors = await run_in_threadpool(cached_vectors, state.pool, request, keys)
    missing = {key: value for key, value in keys.items() if key not in vectors}
    inputs = ([query] if query is not None else []) + list(missing.values())
    generated = await embed(state, inputs) if inputs else []
    added = dict(zip(missing, generated[1:] if query is not None else generated))
    if added:
        await run_in_threadpool(save_vectors, state.pool, request, added)
        vectors.update(added)
    query_vector = generated[0] if query is not None else None
    return query_vector, vectors


async def optional_vectors(state, request, items, query=None):
    if not items or not getattr(state, "embedding_client", None):
        return None, {}
    try:
        return await asyncio.wait_for(vectors_for(state, request, items, query), timeout=3)
    except (APIError, asyncio.TimeoutError, ValueError, MySQLError) as exc:
        logger.warning("NPC memory embedding unavailable: %s", type(exc).__name__)
        return None, {}


async def warm_index(state, request, items):
    await optional_vectors(state, request, items)


def cosine(left, right):
    if not right or len(left) != len(right):
        return 0
    norm = math.hypot(*left) * math.hypot(*right)
    return sum(x * y for x, y in zip(left, right)) / norm if norm else 0


async def search(state, request, sessions):
    query = normalized(request.message)
    query_terms = terms(query)
    if not query_terms and not getattr(state, "embedding_client", None):
        return []
    items = list(records(sessions))
    scored = [(lexical_score(query, query_terms, item), item) for item in items]
    scored.sort(key=lambda pair: (pair[0], pair[1]["game_minute"]), reverse=True)
    query_vector, vectors = await optional_vectors(state, request, [item for _, item in scored[:VECTOR_LIMIT]],
                                                   request.message)
    matches = []
    seen = set()
    for lexical, item in scored:
        semantic = 0
        if query_vector is not None:
            semantic = max(0, cosine(query_vector, vectors.get(cache_key(state.embedding_namespace, item["text"]))))
        if lexical >= 0.15 or semantic >= 0.55:
            score = max(lexical, semantic * 0.8) + min(lexical, semantic) * 0.15
            matches.append((score, item))
    matches.sort(key=lambda pair: (pair[0], pair[1]["game_minute"]), reverse=True)
    selected = []
    for _, item in matches:
        key = normalized(item["text"])
        if key not in seen:
            selected.append(item)
            seen.add(key)
        if len(selected) == CANDIDATE_LIMIT:
            break
    return selected
