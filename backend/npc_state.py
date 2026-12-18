import json
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.paths import PROJECT_ROOT


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
PROMPT_HINT = "\nnpc_state 表示角色当前倾向，结合性格和局势自然体现它。状态值属于游戏内部信息。"


class StateRule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    label: Annotated[str, Field(min_length=1, max_length=64)]
    description: Annotated[str, Field(min_length=1, max_length=600)]
    min: int
    max: int
    step: int = Field(default=1, gt=0)
    max_change_per_adjustment: int = Field(default=1, gt=0)
    allow_llm_adjustment: bool = False

    @model_validator(mode="after")
    def validate_rule(self):
        if self.min > self.max:
            raise ValueError("min must be at most max")
        if self.allow_llm_adjustment and self.max_change_per_adjustment < self.step:
            raise ValueError("max_change_per_adjustment must be at least step")
        return self

    def accepts(self, value):
        return self.min <= value <= self.max and (value - self.min) % self.step == 0


class Snapshot(BaseModel):
    revision: int = 0
    enabled: bool = True
    values: dict[str, int] = Field(default_factory=dict)


def initialize(pool):
    sql = (PROJECT_ROOT / "db" / "010_npc_state.sql").read_text(encoding="utf-8")
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute(sql)


def definitions(state, character_id):
    return getattr(state, "state_rules", {}).get(character_id, {})


def read(pool, player_id, character_id):
    with pool.connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT revision,enabled,values_json FROM npc_state WHERE player_id=%s AND character_id=%s",
                       (player_id, character_id))
        row = cursor.fetchone()
    if row is None:
        return Snapshot()
    revision, enabled, values = row
    return Snapshot(revision=revision, enabled=bool(enabled), values=json.loads(values))


def valid_values(snapshot, rules):
    return {key: value for key, value in snapshot.values.items() if key in rules and rules[key].accepts(value)}


def set_snapshot(pool, request, rules):
    key = (request.player_id, request.character_id)
    for _ in range(8):
        current = read(pool, *key)
        if request.base_revision is not None and request.base_revision != current.revision:
            raise HTTPException(409, "NPC state revision changed")
        values = valid_values(current, rules)
        values.update(request.values)
        enabled = current.enabled if request.enabled is None else request.enabled
        if enabled == current.enabled and values == current.values:
            return current
        updated = Snapshot(revision=current.revision + 1, enabled=enabled, values=values)
        payload = (updated.revision, updated.enabled, json.dumps(updated.values, ensure_ascii=False))
        with pool.connection() as conn, conn.cursor() as cursor:
            if current.revision == 0:
                cursor.execute(
                    "INSERT IGNORE INTO npc_state (player_id,character_id,revision,enabled,values_json) "
                    "VALUES (%s,%s,%s,%s,%s)", (*key, *payload),
                )
            else:
                cursor.execute(
                    "UPDATE npc_state SET revision=%s,enabled=%s,values_json=%s "
                    "WHERE player_id=%s AND character_id=%s AND revision=%s",
                    (*payload, *key, current.revision),
                )
            if cursor.rowcount == 1:
                return updated
    raise HTTPException(409, "NPC state revision changed")


def describe(values, rules):
    return {key: dict(value=value, label=rules[key].label, description=rules[key].description,
                      min=rules[key].min, max=rules[key].max) for key, value in values.items()}


def prompt_context(state, request):
    rules = definitions(state, request.character_id)
    if not rules:
        return {}
    snapshot = read(state.pool, request.player_id, request.character_id)
    if not snapshot.enabled:
        return {}
    values = valid_values(snapshot, rules)
    return {"npc_state": describe(values, rules)} if values else {}
