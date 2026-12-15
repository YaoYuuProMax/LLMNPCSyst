import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from fastapi import HTTPException


@dataclass
class Conversation:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: int = 0


class RequestGate:
    """Bound outstanding writes on one event loop and serialize each NPC conversation."""

    def __init__(self, concurrency=8, max_pending=64):
        if not 1 <= concurrency <= max_pending:
            raise ValueError("Require 1 <= NPC_CONCURRENCY <= NPC_MAX_PENDING")
        self.concurrency = concurrency
        self.slots = None
        self.max_pending = max_pending
        self.pending = 0
        self.conversations = {}

    @asynccontextmanager
    async def hold(self, request):
        if self.pending >= self.max_pending:
            raise HTTPException(503, "NPC service busy", headers={"Retry-After": "1"})
        if self.slots is None:
            self.slots = asyncio.Semaphore(self.concurrency)
        key = (request.player_id, request.character_id)
        conversation = self.conversations.get(key)
        if conversation is None:
            conversation = self.conversations[key] = Conversation()
        conversation.users += 1
        self.pending += 1
        try:
            # Wait for this NPC first so a busy conversation occupies only one slot.
            async with conversation.lock, self.slots:
                yield
        finally:
            conversation.users -= 1
            self.pending -= 1
            if conversation.users == 0:
                del self.conversations[key]
