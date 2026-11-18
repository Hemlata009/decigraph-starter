"""Central relationship semantics registry.

An edge is stored exactly once. Undirected relations normalize endpoint order;
reverse query labels are derived metadata, never separately persisted edges.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class RelationType(str, Enum):
    DEPENDS_ON = "depends_on"
    SUPERSEDES = "supersedes"
    CONFLICTS_WITH = "conflicts_with"
    RELATED_TO = "related_to"

@dataclass(frozen=True)
class RelationshipSpec:
    directionality: str
    reverse_query: str
    must_be_acyclic: bool = False

RELATIONSHIP_REGISTRY: dict[RelationType, RelationshipSpec] = {
    RelationType.DEPENDS_ON: RelationshipSpec("directed", "depended_on_by", True),
    RelationType.SUPERSEDES: RelationshipSpec("directed", "superseded_by", True),
    RelationType.CONFLICTS_WITH: RelationshipSpec("undirected", "conflicts_with", False),
    RelationType.RELATED_TO: RelationshipSpec("undirected", "related_to", False),
}

def relationship_spec(relation: RelationType | str) -> RelationshipSpec:
    try:
        key = relation if isinstance(relation, RelationType) else RelationType(relation)
    except ValueError as exc:
        raise ValueError(f"unsupported relationship type: {relation}") from exc
    return RELATIONSHIP_REGISTRY[key]
