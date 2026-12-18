import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.memory.retrieval import lexical_score, normalized, terms
from backend.npc_state import Identifier, StateRule


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
MAX_TEXT = 600


def split_drafts(source):
    """Keep paragraph boundaries and split long paragraphs at sentence endings."""
    drafts = []
    for line, paragraph in enumerate(source.splitlines(), 1):
        remaining = paragraph.strip()
        part = 1
        while remaining:
            end = min(len(remaining), MAX_TEXT)
            if len(remaining) > MAX_TEXT:
                breaks = re.finditer(r'[。！？.!?][”」"]?', remaining[:MAX_TEXT])
                end = max((match.end() for match in breaks), default=MAX_TEXT)
            drafts.append(dict(id=f"draft_{line}_{part}", text=remaining[:end].strip(), visibility="draft"))
            remaining = remaining[end:].lstrip()
            part += 1
    return drafts


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Label
    text: Label = Field(max_length=MAX_TEXT)
    regions: list[Label] = Field(default_factory=list)
    people: list[Label] = Field(default_factory=list)
    events: list[Label] = Field(default_factory=list)
    eras: list[Label] = Field(default_factory=list)
    decay: float = Field(default=0.35, ge=0, le=1)


class StoryEntry(Entry):
    visibility: Literal["self", "draft"] = "self"


class Knowledge(Entry):
    visibility: Literal["public", "restricted", "draft"] = "draft"
    known_by: list[Label] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_access(self):
        if (self.visibility == "restricted") != bool(self.known_by):
            raise ValueError("仅 restricted 条目需要且必须提供非空 known_by")
        return self


def check_ids(entries):
    if len({item.id for item in entries}) != len(entries):
        raise ValueError("同一份配置中的条目 ID 不能重复")


class CharacterCard(BaseModel):
    model_config = ConfigDict(extra="allow")
    story: list[StoryEntry] = Field(default_factory=list)
    states: dict[Identifier, StateRule] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_ids(self):
        check_ids(self.story)
        return self

    def install(self, state, character_id):
        # Only the base card can be passed directly to pause and evolution prompts.
        state.characters[character_id] = self.model_dump(exclude={"story", "states"})
        state.stories[character_id] = self.story
        if not hasattr(state, "state_rules"):
            state.state_rules = {}
        state.state_rules[character_id] = self.states


class World(BaseModel):
    description: Label
    knowledge: list[Knowledge] = Field(default_factory=list)
    character_tags: dict[Label, set[Label]] = Field(default_factory=dict)
    scene_tags: dict[Label, set[Label]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_ids(self):
        check_ids(self.knowledge)
        return self

    def retrieve(self, character_id, scene_id, query, *, story=None):
        character_tags = self.character_tags.get(character_id, set())
        scene_tags = self.scene_tags.get(scene_id, set())
        query = normalized(query)
        keywords = terms(query)
        ranked = []
        for item in self.knowledge if story is None else story:
            if item.visibility == "draft":
                continue
            if item.visibility == "restricted" and character_id not in item.known_by:
                continue
            labels = item.regions + item.people + item.events + item.eras
            topic = lexical_score(query, keywords, {"text": item.text, "entities": labels})
            if topic < 0.1:
                continue
            # A shared name gives many passages the same lexical floor. Reward
            # the rest of the question before applying the familiarity penalty.
            matched = [tag for tag in labels if len(tag) >= 2 and normalized(tag) in query]
            if matched and keywords:
                detail = keywords - terms(" ".join(matched))
                topic += 0.4 * len(detail & terms(item.text)) / len(keywords)
            personal = character_id in item.people or not character_tags.isdisjoint(labels)
            local = not scene_tags.isdisjoint(labels)
            familiarity = 1 if personal else 0.5 if local else 0
            score = topic * (1 - item.decay * (1 - familiarity))
            if score >= 0.1:
                ranked.append((score, item))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return [item.text for _, item in ranked[:3]]


def world_context(state, request, query):
    world = state.world
    facts = dict(character=state.characters[request.character_id], scene=state.scenes[request.scene_id])
    if isinstance(world, str):
        return dict(facts, world=world)
    facts["world"] = world.description
    selected = world.retrieve(request.character_id, request.scene_id, query)
    if selected:
        facts["world_knowledge"] = selected
    story = state.stories.get(request.character_id)
    if story:
        memories = world.retrieve(request.character_id, request.scene_id, query, story=story)
        if memories:
            facts["character_story"] = memories
    return facts


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="将 UTF-8 世界观原文切分为待审核的知识草稿")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    drafts = split_drafts(args.source.read_text(encoding="utf-8-sig"))
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(drafts, output, indent=2, ensure_ascii=False)
