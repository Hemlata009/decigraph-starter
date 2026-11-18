"""Pydantic models for canonical relationship edges and generated graph indexes."""
from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from pydantic import ConfigDict, Field, model_validator
from decigraph.schema import DECISION_ID_PATTERN, StrictModel
from decigraph.graph.relationships import RelationType, relationship_spec

EDGE_SCHEMA_VERSION = "1.0"
GRAPH_SCHEMA_VERSION = "1.0"


def _edge_digest(source_id: str, relation: str, target_id: str) -> str:
    payload = f"{relation}\0{source_id}\0{target_id}".encode("utf-8")
    return "edge_" + hashlib.sha256(payload).hexdigest()[:32]


class Edge(StrictModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True, use_enum_values=False)
    schema_version: str = EDGE_SCHEMA_VERSION
    edge_id: str
    source_id: str
    relation: RelationType
    target_id: str
    note: str = ""
    created_at: datetime | None = None
    created_by: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_and_fill_id(cls, values: Any) -> Any:
        if not isinstance(values, dict): return values
        data = dict(values)
        source, target, relation = data.get("source_id"), data.get("target_id"), data.get("relation")
        if isinstance(relation, RelationType): relation = relation.value
        if source and target and relation:
            spec = relationship_spec(relation)
            if spec.directionality == "undirected" and target < source:
                data["source_id"], data["target_id"] = target, source
                source, target = target, source
            data.setdefault("edge_id", _edge_digest(source, relation, target))
        return data

    @model_validator(mode="after")
    def validate_edge(self) -> "Edge":
        if self.schema_version != EDGE_SCHEMA_VERSION:
            raise ValueError(f"unsupported edge schema version: {self.schema_version}")
        for field_name in ("source_id", "target_id"):
            value = getattr(self, field_name)
            if not DECISION_ID_PATTERN.fullmatch(value):
                raise ValueError(f"{field_name} must be a DeciGraph decision ID")
        if self.source_id == self.target_id:
            raise ValueError("self-relationships are not allowed")
        spec = relationship_spec(self.relation)
        if spec.directionality == "undirected" and self.target_id < self.source_id:
            raise ValueError("undirected edge endpoints must be canonicalized")
        expected = _edge_digest(self.source_id, self.relation.value, self.target_id)
        if self.edge_id != expected:
            raise ValueError("edge_id does not match the canonical relationship identity")
        if self.created_at is not None and self.created_at.tzinfo is None:
            raise ValueError("created_at must include a timezone")
        return self

    @classmethod
    def create(cls, source_id: str, relation: RelationType | str, target_id: str, *, note: str = "", created_by: str | None = None) -> "Edge":
        return cls(source_id=source_id, relation=relation, target_id=target_id, note=note, created_by=created_by)

    @property
    def directionality(self) -> str:
        return relationship_spec(self.relation).directionality

    @property
    def reverse_query(self) -> str:
        return relationship_spec(self.relation).reverse_query


class GraphAdjacency(StrictModel):
    outgoing: dict[str, list[str]] = Field(default_factory=dict)
    incoming: dict[str, list[str]] = Field(default_factory=dict)
    by_relation: dict[str, list[str]] = Field(default_factory=dict)


class GraphIndex(StrictModel):
    schema_version: str = GRAPH_SCHEMA_VERSION
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    nodes: dict[str, dict[str, Any]]
    edges: dict[str, dict[str, Any]]
    adjacency: GraphAdjacency

    @model_validator(mode="after")
    def require_aware_time(self) -> "GraphIndex":
        if self.generated_at.tzinfo is None:
            raise ValueError("generated_at must include a timezone")
        return self

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
