from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field




class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    request_id: str = Field(min_length=1, max_length=64, description="同一次请求重试时复用此 ID")
    player_id: str = Field(min_length=1, max_length=64, description="标识玩家在当前存档中的身份")
    character_id: str = Field(min_length=1, max_length=64)
    scene_id: str = Field(min_length=1, max_length=64)
    game_minute: int = Field(ge=0, description="从游戏起点累计的分钟数")


class SpeechRequest(ChatRequest):
    player_returned: bool = Field(False, description="本次发言同时标记玩家回来")


class MessageRequest(SpeechRequest):
    message: str = Field(min_length=1, max_length=4000)


class IdleRequest(ChatRequest):
    key: str = Field(min_length=1, max_length=64, coerce_numbers_to_str=True)
    event: str = Field(min_length=1, max_length=4000)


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


class WrapupRequest(SpeechRequest):
    mode: Literal["required", "optional"]
    reason: Optional[str] = Field(None, min_length=1, max_length=2000)
    message: Optional[str] = Field(None, min_length=1, max_length=4000)


class SpeechResult(BaseModel):
    reply: Optional[str]
    end_dialogue: bool


class ModelReply(SpeechResult):
    model_config = ConfigDict(extra="forbid", strict=True)
    revealed_lead_keys: list[str]


class EventReceipt(BaseModel):
    recorded: Literal[True] = True

