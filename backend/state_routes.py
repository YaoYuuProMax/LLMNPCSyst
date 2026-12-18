from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, model_validator
from starlette.concurrency import run_in_threadpool

from backend import npc_state
from backend.behavior.routes import Payload, Text
from backend.evolution.routes import ask
from backend.npc_state import Identifier, Snapshot
from backend.world import world_context


router = APIRouter(prefix="/npc/state", tags=["NPC state"])


class StateTarget(Payload):
    player_id: Identifier
    character_id: Identifier


class StateSet(StateTarget):
    enabled: Optional[bool] = None
    values: dict[Identifier, int] = Field(default_factory=dict)
    base_revision: Optional[int] = Field(None, ge=0)

    @model_validator(mode="after")
    def has_change(self):
        if self.enabled is None and not self.values:
            raise ValueError("Provide enabled or at least one state value")
        return self


class AdjustmentRequest(StateTarget):
    scene_id: Identifier
    event: Text


class Assessment(Payload):
    assessment: str = Field(min_length=1, max_length=600)


class Deltas(Payload):
    deltas: dict[Identifier, int]


class Change(Payload):
    before: int
    delta: int
    after: int


class Proposal(Payload):
    assessment: str
    base_revision: int
    changes: dict[str, Change]


def rules_for(state, character_id):
    if character_id not in state.characters:
        raise HTTPException(404, "Unknown character")
    return npc_state.definitions(state, character_id)


@router.get("", response_model=Snapshot)
def read_state(http: Request, player_id: Identifier, character_id: Identifier):
    state = http.app.state
    rules = rules_for(state, character_id)
    snapshot = npc_state.read(state.pool, player_id, character_id)
    snapshot.values = npc_state.valid_values(snapshot, rules)
    return snapshot


@router.post("/set", response_model=Snapshot)
def set_state(request: StateSet, http: Request):
    state = http.app.state
    rules = rules_for(state, request.character_id)
    for key, value in request.values.items():
        if key not in rules or not rules[key].accepts(value):
            raise HTTPException(422, f"Unknown or out-of-range state value: {key}")
    return npc_state.set_snapshot(state.pool, request, rules)


@router.post("/adjust", response_model=Proposal)
async def propose_adjustment(request: AdjustmentRequest, http: Request):
    state = http.app.state
    rules = rules_for(state, request.character_id)
    if request.scene_id not in state.scenes:
        raise HTTPException(404, "Unknown scene")
    async with state.gate.hold(request):
        snapshot = await run_in_threadpool(npc_state.read, state.pool, request.player_id, request.character_id)
        values = npc_state.valid_values(snapshot, rules)
        adjustable = {key: rules[key] for key in values if rules[key].allow_llm_adjustment}
        if not adjustable:
            return Proposal(assessment="当前没有已设置且允许自主调整的状态。", base_revision=snapshot.revision,
                            changes={})
        facts = dict(**world_context(state, request, request.event), event=request.event,
                     npc_state=npc_state.describe(values, rules))
        assessment = await ask(
            state, "扮演该 NPC。结合性格、事件和当前状态，用一两句话说明你此刻的感受。"
                   "只输出 assessment 字段，不输出数值变化。", facts, Assessment,
        )
        result = await ask(
            state, "根据角色的感受和事件评估状态改变量。只输出 deltas 对象，键必须来自 adjustable_states，"
                   "值为有符号整数。变化须符合步长、范围和单次修改上限。没有需要改变的状态时输出空对象。",
            dict(facts, assessment=assessment.assessment,
                 adjustable_states={key: rule.model_dump() for key, rule in adjustable.items()}), Deltas,
        )
        changes = {}
        for key, delta in result.deltas.items():
            rule = adjustable.get(key)
            if rule is None or abs(delta) > rule.max_change_per_adjustment or not rule.accepts(values[key] + delta):
                raise HTTPException(502, f"Invalid NPC state adjustment: {key}")
            if delta:
                changes[key] = Change(before=values[key], delta=delta, after=values[key] + delta)
        return Proposal(assessment=assessment.assessment, base_revision=snapshot.revision, changes=changes)
