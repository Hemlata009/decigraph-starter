import pytest
from decigraph.repositories.errors import DecisionAlreadyExists, RevisionConflict
from decigraph.repositories.filesystem import MarkdownDecisionRepository
from decigraph.schema import DecisionQuery
from conftest import decision

def test_decision_created_under_decisions_directory(tmp_path):
    repo = MarkdownDecisionRepository(tmp_path)
    item = repo.create(decision("Use PostgreSQL"))
    assert (tmp_path / ".decisions" / "decisions" / f"{item.id}.md").exists()

def test_create_and_get_round_trip(tmp_path):
    repo = MarkdownDecisionRepository(tmp_path)
    item = repo.create(decision("Use PostgreSQL"))
    assert repo.get(item.id).title == item.title

def test_duplicate_create_is_rejected(tmp_path):
    repo = MarkdownDecisionRepository(tmp_path)
    item = decision("Use PostgreSQL")
    repo.create(item)
    with pytest.raises(DecisionAlreadyExists): repo.create(item)

def test_update_increments_revision(tmp_path):
    repo = MarkdownDecisionRepository(tmp_path)
    item = repo.create(decision("Use PostgreSQL"))
    changed = item.model_copy(update={"title": "Use PostgreSQL for payments"})
    updated = repo.update(changed, expected_revision=1)
    assert updated.revision == 2
    assert repo.get(item.id).title == "Use PostgreSQL for payments"

def test_stale_revision_is_rejected(tmp_path):
    repo = MarkdownDecisionRepository(tmp_path)
    item = repo.create(decision("Use PostgreSQL"))
    with pytest.raises(RevisionConflict): repo.update(item, expected_revision=2)

def test_list_all_is_not_limited_to_query_default(tmp_path):
    repo = MarkdownDecisionRepository(tmp_path)
    items = [repo.create(decision(f"Decision number {i:04d}")) for i in range(1005)]
    assert len(repo.list_all()) == 1005
    assert len(repo.list(DecisionQuery(limit=100))) == 100
