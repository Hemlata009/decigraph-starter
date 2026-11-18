"""Append-only journal of service actions: one small JSON file per event.

One file per event keeps the journal free of Git merge conflicts. Events record
what changed (who, what, when, before/after), not full copies of records.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator

from decigraph.schema import StrictModel
from decigraph.service.actors import Actor
from decigraph.service.errors import RepositoryUnreadable

JOURNAL_SCHEMA_VERSION = "1.0"


class RecordChange(StrictModel):
    record_id: str
    kind: Literal["decision", "edge"]
    change: Literal["created", "updated", "deleted"]
    # Revisions and statuses apply to decisions only; they stay None for edges.
    before_revision: int | None = None
    after_revision: int | None = None
    before_status: str | None = None
    after_status: str | None = None


class JournalEvent(StrictModel):
    schema_version: str = JOURNAL_SCHEMA_VERSION
    event_id: Annotated[str, Field(pattern=r"^evt_[0-9a-f]{32}$")] = Field(default_factory=lambda: f"evt_{uuid.uuid4().hex}")
    timestamp: datetime
    actor: Actor
    action: str
    decision_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    changes: list[RecordChange] = Field(default_factory=list)
    note: str = ""

    @field_validator("timestamp")
    @classmethod
    def require_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamp must include a timezone")
        return value

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, value: str) -> str:
        if value != JOURNAL_SCHEMA_VERSION:
            raise ValueError(f"unsupported journal schema version: {value}")
        return value


def serialize_event(event: JournalEvent) -> str:
    return json.dumps(event.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


class JournalRepository:
    """Reads journal events and names their files; writing goes through the unit of work."""

    def __init__(self, base_dir: str | Path) -> None:
        self.storage_dir = Path(base_dir) / "journal"
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, event: JournalEvent) -> Path:
        stamp = event.timestamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return self.storage_dir / f"{stamp}_{event.event_id.removeprefix('evt_')}.json"

    def list_all(self) -> list[JournalEvent]:
        """All events, oldest first. Raises RepositoryUnreadable naming every bad file."""
        events: list[JournalEvent] = []
        unreadable: list[Path] = []
        for path in sorted(self.storage_dir.glob("*.json")):
            try:
                events.append(JournalEvent.model_validate(json.loads(path.read_text(encoding="utf-8"))))
            except Exception:
                unreadable.append(path)
        if unreadable:
            raise RepositoryUnreadable(unreadable)
        return events
