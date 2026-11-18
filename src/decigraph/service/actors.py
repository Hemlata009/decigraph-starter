"""Who is performing an action: a person or an AI agent."""
from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import Field

from decigraph.schema import StrictModel


class ActorKind(str, Enum):
    HUMAN = "human"
    AGENT = "agent"


class Actor(StrictModel):
    kind: ActorKind
    id: Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\s:]+$")]

    def label(self) -> str:
        """Stable text form stored in records, e.g. ``agent:claude-code``."""
        return f"{self.kind}:{self.id}"

    @classmethod
    def human(cls, id: str) -> "Actor":
        return cls(kind=ActorKind.HUMAN, id=id)

    @classmethod
    def agent(cls, id: str) -> "Actor":
        return cls(kind=ActorKind.AGENT, id=id)
