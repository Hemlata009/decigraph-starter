import pytest
from pydantic import ValidationError
from decigraph.graph.models import Edge
from decigraph.graph.relationships import RelationType, relationship_spec
from decigraph.graph.repository import JSONEdgeRepository

A = "dec_" + "a" * 32
B = "dec_" + "b" * 32

def test_edge_has_deterministic_identity():
    e1 = Edge.create(A, "depends_on", B)
    e2 = Edge.create(A, "depends_on", B)
    assert e1.edge_id == e2.edge_id

def test_undirected_edge_normalizes_endpoints():
    forward = Edge.create(A, "conflicts_with", B)
    reverse = Edge.create(B, "conflicts_with", A)
    assert forward.edge_id == reverse.edge_id
    assert (forward.source_id, forward.target_id) == (reverse.source_id, reverse.target_id)

def test_directed_edge_preserves_direction():
    forward = Edge.create(A, "depends_on", B)
    reverse = Edge.create(B, "depends_on", A)
    assert forward.edge_id != reverse.edge_id
    assert forward.source_id == A and reverse.source_id == B

def test_self_edge_is_rejected():
    with pytest.raises(ValidationError): Edge.create(A, "related_to", A)

def test_registry_exposes_reverse_query_not_extra_edge():
    assert relationship_spec("depends_on").reverse_query == "depended_on_by"
    assert relationship_spec("supersedes").reverse_query == "superseded_by"

def test_edge_repository_persists_canonical_json(tmp_path):
    repo = JSONEdgeRepository(tmp_path)
    edge = Edge.create(A, "related_to", B)
    repo.create(edge)
    assert repo.get(edge.edge_id) == edge
    assert len(repo.list_all()) == 1

def test_duplicate_symmetric_edge_is_idempotent(tmp_path):
    repo = JSONEdgeRepository(tmp_path)
    edge1 = Edge.create(A, "related_to", B)
    edge2 = Edge.create(B, "related_to", A)
    repo.create(edge1)
    repo.create(edge2)
    assert len(repo.list_all()) == 1
