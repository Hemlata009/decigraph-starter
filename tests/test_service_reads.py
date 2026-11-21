import pytest
from decigraph import Decision, DecisionQuery, Scope
from decigraph.service import NotFound, RepositoryUnreadable
from conftest import repo_snapshot

def add(service, human, title, summary="S", **scope):
    return service.propose(Decision(title=title, summary=summary, scope=Scope(**scope)), actor=human).decisions[0]

def test_search_text_filters_and_order(service, human):
    pg = add(service, human, "Use PostgreSQL", "Relational store", components=["payments"], tags=["db"])
    redis = add(service, human, "Cache with Redis", "Speeds up POSTGRESQL reads", components=["api"], tags=["db", "cache"])
    kafka = add(service, human, "Use Kafka", "Event bus", components=["api"])
    assert [d.id for d in service.search("postgresql")] == [pg.id, redis.id]          # title match outranks summary match
    assert [d.id for d in service.search("postgresql", DecisionQuery(component="api"))] == [redis.id]
    assert [d.id for d in service.search(query=DecisionQuery(tags=["db", "cache"]))] == [redis.id]
    assert {d.id for d in service.search()} == {pg.id, redis.id, kafka.id}
    assert {d.id for d in service.search("   ")} == {pg.id, redis.id, kafka.id}
    assert service.search("no such words") == []
    assert len(service.search(query=DecisionQuery(limit=2))) == 2

def test_search_looks_in_context_and_rationale(service, human):
    d = service.propose(Decision(title="Pick a queue", summary="S", context="Throughput matters", rationale="Kafka scales"), actor=human).decisions[0]
    assert [x.id for x in service.search("THROUGHPUT")] == [d.id]
    assert [x.id for x in service.search("kafka scales")] == [d.id]

def test_search_limit_applies_after_text_filter(service, human):
    target = add(service, human, "Needle decision")
    for i in range(3):
        add(service, human, f"Filler {i}")
    assert [d.id for d in service.search("needle", DecisionQuery(limit=1))] == [target.id]

def test_search_by_status_and_path(service, human):
    a = add(service, human, "A title", paths=["src/payments"]); add(service, human, "B title", paths=["docs"])
    service.accept(a.id, actor=human)
    assert [d.id for d in service.search(query=DecisionQuery(statuses={"accepted"}))] == [a.id]
    assert [d.id for d in service.search(query=DecisionQuery(path="src/payments/api.py"))] == [a.id]
    assert [d.id for d in service.search(query=DecisionQuery(path="src"))] == [a.id]

def test_related_directions_and_labels(service, human):
    pay, auth, cache = add(service, human, "Payments"), add(service, human, "Auth"), add(service, human, "Cache")
    service.link(pay.id, "depends_on", auth.id, actor=human)
    service.link(auth.id, "conflicts_with", cache.id, actor=human)
    out = service.related(pay.id)
    assert [(r.decision.id, r.relation, r.direction, r.label) for r in out] == [(auth.id, "depends_on", "outgoing", "depends_on")]
    both = {(r.decision.id, r.direction, r.label) for r in service.related(auth.id)}
    assert both == {(pay.id, "incoming", "depended_on_by"), (cache.id, "undirected", "conflicts_with")}
    assert [r.decision.id for r in service.related(auth.id, direction="outgoing")] == [cache.id]
    assert {r.decision.id for r in service.related(auth.id, direction="incoming")} == {pay.id, cache.id}
    assert [r.decision.id for r in service.related(auth.id, relation="depends_on")] == [pay.id]
    assert service.related(cache.id, relation="depends_on") == []
    with pytest.raises(ValueError):
        service.related(auth.id, direction="sideways")
    with pytest.raises(ValueError):
        service.related(auth.id, relation="blocks")
    with pytest.raises(NotFound):
        service.related("dec_" + "f" * 32)

def test_related_skips_edges_to_missing_decisions(service, human):
    from decigraph import Edge
    a = add(service, human, "A title")
    service.edges.create(Edge.create(a.id, "related_to", "dec_" + "0" * 32))
    assert service.related(a.id) == []

def test_history_is_per_decision_oldest_first(service, human, agent):
    a, b = add(service, agent, "A title"), add(service, human, "B title")
    service.accept(a.id, actor=agent); service.link(a.id, "related_to", b.id, actor=human); service.confirm(a.id, actor=human)
    assert [e.action for e in service.history(a.id)] == ["propose", "accept", "link", "confirm"]
    assert [e.action for e in service.history(b.id)] == ["propose", "link"]
    with pytest.raises(NotFound):
        service.history("dec_" + "f" * 32)

def test_reads_write_nothing(service, human):
    a = add(service, human, "A title")
    before = repo_snapshot(service.repository_root)
    service.get(a.id); service.search("a"); service.related(a.id); service.history(a.id); service.validate()
    assert repo_snapshot(service.repository_root) == before

def test_validate_reports_and_unparseable_journal_blocks_history(service, human, agent):
    a = add(service, agent, "A title"); service.accept(a.id, actor=agent)
    report = service.validate()
    assert report.is_valid and [w.code for w in report.warnings] == ["unconfirmed_agent_decision"]
    bad = service.journal.storage_dir / "20260101T000000000000Z_broken.json"
    bad.write_text("{ not json", encoding="utf-8")
    with pytest.raises(RepositoryUnreadable) as info:
        service.history(a.id)
    assert info.value.paths == [bad]
