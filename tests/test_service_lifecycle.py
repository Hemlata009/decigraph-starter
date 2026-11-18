from datetime import datetime, timedelta, timezone
import pytest
from decigraph import DecisionService, GraphValidator
from decigraph.repositories.errors import RevisionConflict
from decigraph.service import InvalidAction, NotFound, PolicyViolation
from conftest import repo_snapshot

T0 = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)

@pytest.fixture
def clocked(tmp_path):
    ticks = iter(T0 + timedelta(minutes=i) for i in range(100))
    return DecisionService(tmp_path, clock=lambda: next(ticks))

def proposed(service, make_decision, actor, title="Use PostgreSQL"):
    return service.propose(make_decision(title), actor=actor).decisions[0]

def test_human_accept(clocked, make_decision, human, agent):
    d = proposed(clocked, make_decision, agent)
    result = clocked.accept(d.id, actor=human, note="agreed in review")
    a = result.decisions[0]
    assert (a.status, a.revision, a.decided_by, a.approval.mode) == ("accepted", 2, "human:divyam", "human")
    assert a.decided_at == a.updated_at == T0 + timedelta(minutes=1) and a.created_at == T0
    assert result.warnings == [] and result.event.note == "agreed in review"
    assert result.event.timestamp == T0 + timedelta(minutes=1)
    c = result.event.changes[0]
    assert (c.change, c.before_revision, c.after_revision, c.before_status, c.after_status) == ("updated", 1, 2, "proposed", "accepted")

def test_agent_accept_is_marked_and_warned_until_confirmed(clocked, make_decision, human, agent):
    d = proposed(clocked, make_decision, agent)
    result = clocked.accept(d.id, actor=agent)
    a = result.decisions[0]
    assert (a.decided_by, a.approval.mode, a.approval.confirmed_by) == ("agent:claude-code", "agent", None)
    assert [w.code for w in result.warnings] == ["unconfirmed_agent_decision"]
    c = clocked.confirm(d.id, actor=human).decisions[0]
    assert (c.status, c.revision, c.decided_by, c.approval.confirmed_by) == ("accepted", 3, "agent:claude-code", "human:divyam")
    assert c.approval.confirmed_at is not None
    assert GraphValidator().validate(*clocked._load()).warnings == []

def test_agent_accept_refused_when_switched_off(clocked, make_decision, agent):
    d = proposed(clocked, make_decision, agent)
    (clocked.base_dir / "config.yaml").write_text("allow_agent_accept: false\n", encoding="utf-8")
    before = repo_snapshot(clocked.repository_root)
    with pytest.raises(PolicyViolation):
        clocked.accept(d.id, actor=agent)
    assert repo_snapshot(clocked.repository_root) == before

@pytest.mark.parametrize("action", ["reject", "deprecate"])
def test_agent_cannot_reject_or_deprecate_even_its_own(clocked, make_decision, agent, action):
    d = proposed(clocked, make_decision, agent)
    with pytest.raises(PolicyViolation):
        getattr(clocked, action)(d.id, actor=agent, reason="changed my mind")

def test_agent_cannot_confirm(clocked, make_decision, agent):
    d = proposed(clocked, make_decision, agent); clocked.accept(d.id, actor=agent)
    with pytest.raises(PolicyViolation):
        clocked.confirm(d.id, actor=agent)

def test_human_reject_and_deprecate(clocked, make_decision, human):
    r = clocked.reject(proposed(clocked, make_decision, human, "A title").id, actor=human, reason="too costly")
    assert (r.decisions[0].status, r.decisions[0].approval.mode, r.event.note) == ("rejected", "human", "too costly")
    assert r.decisions[0].decided_by == "human:divyam"
    d = proposed(clocked, make_decision, human, "B title"); clocked.accept(d.id, actor=human)
    dep = clocked.deprecate(d.id, actor=human, reason="no longer used")
    assert (dep.decisions[0].status, dep.decisions[0].revision, dep.event.note) == ("deprecated", 3, "no longer used")
    assert dep.decisions[0].decided_by == "human:divyam"

def test_wrong_state_is_invalid_action_and_writes_nothing(clocked, make_decision, human):
    d = proposed(clocked, make_decision, human); clocked.accept(d.id, actor=human)
    before = repo_snapshot(clocked.repository_root)
    for call in (lambda: clocked.accept(d.id, actor=human),
                 lambda: clocked.reject(d.id, actor=human, reason="late"),
                 lambda: clocked.confirm(d.id, actor=human)):          # human-accepted: nothing to confirm
        with pytest.raises(InvalidAction):
            call()
    assert repo_snapshot(clocked.repository_root) == before
    clocked.deprecate(d.id, actor=human, reason="done")
    with pytest.raises(InvalidAction):
        clocked.deprecate(d.id, actor=human, reason="again")
    assert len(clocked.journal.list_all()) == 3          # propose, accept, deprecate

def test_confirm_twice_is_invalid(clocked, make_decision, human, agent):
    d = proposed(clocked, make_decision, agent); clocked.accept(d.id, actor=agent); clocked.confirm(d.id, actor=human)
    with pytest.raises(InvalidAction):
        clocked.confirm(d.id, actor=human)

@pytest.mark.parametrize("reason", ["", "   "])
def test_blank_reason_is_invalid(clocked, make_decision, human, reason):
    d = proposed(clocked, make_decision, human)
    with pytest.raises(InvalidAction):
        clocked.reject(d.id, actor=human, reason=reason)
    with pytest.raises(InvalidAction):
        clocked.deprecate(d.id, actor=human, reason=reason)

def test_expected_revision_and_unknown_id(clocked, make_decision, human):
    d = proposed(clocked, make_decision, human)
    with pytest.raises(RevisionConflict):
        clocked.accept(d.id, actor=human, expected_revision=7)
    assert clocked.accept(d.id, actor=human, expected_revision=1).decisions[0].revision == 2
    with pytest.raises(NotFound):
        clocked.accept("dec_" + "f" * 32, actor=human)
