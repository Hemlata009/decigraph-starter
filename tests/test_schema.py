from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from decigraph.schema import Decision, DecisionStatus, SCHEMA_VERSION
from conftest import decision

def test_decision_has_stable_decigraph_id():
    item = decision("Use PostgreSQL")
    assert item.id.startswith("dec_") and len(item.id) == 36

def test_decision_schema_v11():
    assert decision("A valid title").schema_version == "1.1"
    assert SCHEMA_VERSION == "1.1"

def test_decision_records_do_not_embed_relationships():
    with pytest.raises(ValidationError):
        Decision(title="Use PostgreSQL", summary="A summary", relationships=[])

def test_accepted_decision_requires_decision_metadata():
    with pytest.raises(ValidationError):
        Decision(title="Use PostgreSQL", summary="A summary", status="accepted")

def test_accepted_decision_with_metadata_is_valid():
    item = decision("Use PostgreSQL", status=DecisionStatus.ACCEPTED)
    assert item.status == DecisionStatus.ACCEPTED

def test_timezone_naive_timestamps_are_rejected():
    with pytest.raises(ValidationError):
        Decision(title="Use PostgreSQL", summary="A summary", created_at=datetime(2026, 1, 1))

def test_duplicate_scope_values_are_removed():
    item = decision("Use PostgreSQL", components=["payments", "payments"])
    assert item.scope.components == ["payments"]
