from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator




class ChatRequestBase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    request_id: str = Field(min_length=1, max_length=64, description="同一次请求重试时复用此 ID")
    player_id: str = Field(min_length=1, max_length=64, description="标识玩家在当前存档中的身份")
    scene_id: str = Field(min_length=1, max_length=64)
    game_minute: int = Field(ge=0, description="从游戏起点累计的分钟数")


class ChatRequest(ChatRequestBase):
    character_id: str = Field(min_length=1, max_length=64)


class SpeechRequest(ChatRequest):
    session_id: Optional[str] = Field(None, min_length=1, max_length=64)
    player_returned: bool = Field(False, description="本次发言同时标记玩家回来")


class MessageRequest(SpeechRequest):
    message: str = Field(min_length=1, max_length=4000)


class IdleRequest(ChatRequest):
    key: str = Field(min_length=1, max_length=64, coerce_numbers_to_str=True)
    event: str = Field(min_length=1, max_length=4000)


class IdleBroadcastRequest(ChatRequestBase):
    character_ids: Union[
        Literal["all"],
        Annotated[list[Annotated[str, Field(min_length=1, max_length=64)]], Field(min_length=1)],
    ] = Field(description="接收事件的角色 ID 列表，或字符串 all（所有已配置角色）")
    key: str = Field(min_length=1, max_length=64, coerce_numbers_to_str=True)
    event: str = Field(min_length=1, max_length=4000)


class BroadcastRecipientResult(BaseModel):
    recorded: bool
    status: int
    detail: Optional[Union[str, dict]] = None


class BroadcastReceipt(BaseModel):
    recorded: bool = Field(description="是否全部接收者均已成功记录")
    results: dict[str, BroadcastRecipientResult]


class LeadRequest(IdleRequest):
    clue: str = Field(min_length=1, max_length=4000)
    willingness: Literal[0, 1, 2]
    disclose_when: str = Field(min_length=1, max_length=2000)
    memory_event: Optional[str] = Field(None, min_length=1, max_length=4000,
                                        description="可选的持有记录，例如：你持有了一瓶酒。具体经过请使用事件接口。")


class LeadRemovalRequest(ChatRequest):
    key: str = Field(min_length=1, max_length=64, coerce_numbers_to_str=True)
    memory_event: Optional[str] = Field(None, min_length=1, max_length=4000,
                                        description="可选的持有记录，例如：你不再持有这瓶酒。具体经过请使用事件接口。")


class SlotRequest(ChatRequest):
    boundary: Literal["left", "returned"]


class SessionOpenRequest(ChatRequest):
    session_id: str = Field(min_length=1, max_length=64)


class SessionCloseRequest(ChatRequest):
    session_id: str = Field(min_length=1, max_length=64)


class SessionTarget(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    player_id: str = Field(min_length=1, max_length=64)
    character_id: str = Field(min_length=1, max_length=64)


class SessionDialogueLine(BaseModel):
    game_minute: int
    speaker: Literal["player", "npc"]
    text: str
    turn_revision: int


class ActiveSession(BaseModel):
    session_id: str
    scene_id: str
    start_revision: int
    start_minute: int
    last_turn_minute: Optional[int]
    dialogue: Optional[list[SessionDialogueLine]] = None


class ActiveSessionSnapshot(BaseModel):
    active: bool
    session: Optional[ActiveSession]
    latest_revision: int
    latest_game_minute: Optional[int]


class WrapupRequest(SpeechRequest):
    mode: Literal["required", "optional"]
    reason: Optional[str] = Field(None, min_length=1, max_length=2000)
    message: Optional[str] = Field(None, min_length=1, max_length=4000)


class SpeechResult(BaseModel):
    reply: Optional[str]
    end_dialogue: bool
    revealed_lead_keys: list[str] = Field(default_factory=list, description="本次正式台词中新透露的线索 key")


class ModelReply(SpeechResult):
    model_config = ConfigDict(extra="forbid", strict=True)
    revealed_lead_keys: list[str]


class LeadStatus(BaseModel):
    revealed: bool


class LeadStatusSnapshot(BaseModel):
    revision: int
    leads: dict[str, LeadStatus]


class PauseDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    decision: Literal["reply", "think", "recall"]
    prelude: Optional[str] = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def match_prelude_to_decision(self):
        if (self.decision in {"think", "recall"}) != (self.prelude is not None):
            raise ValueError("Only think and recall require a prelude")
        if self.prelude and len(self.prelude.splitlines()) != 1:
            raise ValueError("The prelude must be one line")
        return self


class SessionDecision(PauseDecision):
    decision: Literal["reply", "think", "recall", "clarify"]
    session_id: Optional[str] = Field(min_length=1, max_length=64)
    memory_ids: list[str] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def match_session_to_decision(self):
        if (self.decision == "recall") != (self.session_id is not None):
            raise ValueError("Only recall selects a past session")
        return self


class EventReceipt(BaseModel):
    recorded: Literal[True] = True

