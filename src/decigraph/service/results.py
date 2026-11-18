"""Typed return values of the Decision Service."""
from __future__ import annotations

from dataclasses import dataclass

from decigraph.graph.models import Edge
from decigraph.graph.validation import ValidationIssue
from decigraph.schema import Decision
from decigraph.service.journal import JournalEvent


@dataclass(frozen=True)
class ActionResult:
    """What one write action did. ``event`` is None only when nothing had to change."""

    action: str
    decisions: list[Decision]
    edges: list[Edge]
    removed_edges: list[str]
    event: JournalEvent | None
    warnings: list[ValidationIssue]


@dataclass(frozen=True)
class RelatedDecision:
    """A neighbouring decision, seen from the decision that was asked about."""

    decision: Decision
    edge: Edge
    relation: str
    direction: str  # "outgoing", "incoming" or "undirected"
    label: str      # relation name, or its reverse-query label for incoming edges
