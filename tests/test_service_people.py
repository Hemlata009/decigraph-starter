"""Who was involved, comments, implementation links, short IDs and path lookups."""
from datetime import date
import pytest
from decigraph import Decision, Scope
from decigraph.service import Actor, InvalidAction, NotFound, PolicyViolation
from conftest import repo_snapshot

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
AGENT = Actor.agent("claude-code", on_behalf_of="chen@example.com")


def add(service, title, actor=ASHA, **scope):
    return service.propose(Decision(title=title, summary="S", scope=Scope(**scope)), actor=actor).decisions[0]


def test_participants_lists_everyone_with_their_roles(service):
    d = add(service, "Use PostgreSQL", actor=AGENT)
    service.comment(d.id, actor=BEN, text="What about connection limits?")
    service.accept(d.id, actor=AGENT)
    service.confirm(d.id, actor=ASHA)
    service.implement(d.id, actor=AGENT, commits=["abc1234"])
    people = {p.label: p for p in service.participants(d.id)}
    assert people["agent:claude-code"].roles == ("approver", "implementer", "proposer")
    assert people["human:chen@example.com"].roles == ("sponsor",)       # the person the agent worked for
    assert people["human:ben@example.com"].roles == ("commenter",) and people["human:ben@example.com"].name == "Ben Okoro"
    assert people["human:asha@example.com"].roles == ("confirmer",)
    assert [p.label for p in service.participants(d.id)][0] == "agent:claude-code"   # earliest first
    assert people["agent:claude-code"].actions == 3


def test_comment_is_journaled_and_changes_no_record(service):
    d = add(service, "Use PostgreSQL")
    path = service.decisions.path_for(d.id)
    before = path.read_bytes()
    result = service.comment(d.id, actor=BEN, text="  Check the licence  ")
    assert path.read_bytes() == before and result.decisions == []
    event = service.history(d.id)[-1]
    assert (event.action, event.note, event.changes, event.decision_ids) == ("comment", "Check the licence", [], [d.id])
    with pytest.raises(InvalidAction, match="needs some text"):
        service.comment(d.id, actor=BEN, text="   ")


def test_implement_merges_commits_and_is_a_no_op_when_nothing_is_new(service):
    d = add(service, "Use PostgreSQL")
    first = service.implement(d.id, actor=ASHA, commits=["abc1234", " abc1234 "], pull_requests=["#12"])
    impl = first.decisions[0].implementation
    assert (impl.commits, impl.pull_requests, impl.status) == (["abc1234"], ["#12"], "in_progress")
    before = repo_snapshot(service.repository_root)
    again = service.implement(d.id, actor=ASHA, commits=["abc1234"])
    assert again.event is None and repo_snapshot(service.repository_root) == before
    done = service.implement(d.id, actor=ASHA, commits=["def5678"], status="implemented")
    assert done.decisions[0].implementation.commits == ["abc1234", "def5678"]
    assert done.decisions[0].implementation.status == "implemented"
    with pytest.raises(InvalidAction):
        service.implement(d.id, actor=ASHA, status="finished")


def test_short_ids_resolve_everywhere_and_ambiguity_is_reported(service):
    d = add(service, "Use PostgreSQL")
    assert service.get(d.id[:12]).id == d.id and service.get(d.id[4:10]).id == d.id
    assert service.resolve(d.short_id) == d.id
    assert service.accept(d.short_id, actor=ASHA).decisions[0].status == "accepted"
    clash_a = Decision(id="dec_" + "ab" * 16, title="First twin", summary="S")
    clash_b = Decision(id="dec_" + "ab" * 15 + "cd", title="Second twin", summary="S")
    service.propose(clash_a, actor=ASHA); service.propose(clash_b, actor=ASHA)
    with pytest.raises(InvalidAction, match="matches 2 decisions"):
        service.get("dec_abab")
    for missing in ("dec_ffff", "abc", "dec_", "zzzz"):
        with pytest.raises(NotFound):
            service.get(missing)
    link = service.link(clash_a.id[:36], "related_to", d.short_id, actor=ASHA)
    assert link.edges[0].target_id in (d.id, clash_a.id)
    service.unlink(d.short_id, "related_to", clash_a.id, actor=ASHA)
    assert service.related(d.id) == []


def test_applicable_returns_accepted_decisions_most_specific_first(service):
    wide = add(service, "Layered architecture", paths=["src"])
    narrow = add(service, "Payments use the ledger", paths=["src/payments"])
    globbed = add(service, "Tests use pytest", paths=["**/test_*.py"])
    pending = add(service, "Not decided yet", paths=["src/payments"])
    for d in (wide, narrow, globbed):
        service.accept(d.id, actor=ASHA)
    found = service.applicable("src/payments/api.py")
    assert [(a.decision.id, a.matched) for a in found] == [(narrow.id, "src/payments"), (wide.id, "src")]
    assert [a.decision.id for a in service.applicable("src/payments/test_api.py")] == [narrow.id, wide.id, globbed.id]
    assert service.applicable("docs/readme.md") == []
    both = service.applicable("src/payments/api.py", statuses=("accepted", "proposed"))
    assert pending.id in [a.decision.id for a in both]


def test_validate_can_flag_overdue_reviews_and_missing_paths(service):
    (service.repository_root / "src").mkdir()
    stale = service.propose(Decision(title="Temporary workaround", summary="S", review_by=date(2026, 1, 1),
                                     scope=Scope(paths=["src", "gone/away", "lib/**/*.py"])), actor=ASHA).decisions[0]
    fresh = service.propose(Decision(title="Long-term choice", summary="S", review_by=date(2099, 1, 1)), actor=ASHA).decisions[0]
    assert service.validate(check_files=True).warnings == []            # proposals are not checked
    service.accept(stale.id, actor=ASHA); service.accept(fresh.id, actor=ASHA)
    assert service.validate().warnings == []                              # off by default
    warnings = {w.code: w for w in service.validate(check_files=True).warnings}
    assert set(warnings) == {"review_overdue", "scope_path_missing"}
    assert "gone/away" in warnings["scope_path_missing"].message and "src," not in warnings["scope_path_missing"].message
    assert warnings["review_overdue"].decision_ids == (stale.id,)


def test_ranked_search_uses_word_prefixes_and_ignores_filler_words(service):
    pg = add(service, "Use PostgreSQL for orders", tags=["database"])
    cache = service.propose(Decision(title="Cache product pages", summary="Redis in front of the database",
                                     rationale="Postgres read load was too high"), actor=ASHA).decisions[0]
    add(service, "Adopt trunk-based development")
    assert [d.id for d in service.search("which database for the orders")] == [pg.id, cache.id]
    assert [d.id for d in service.search("postgres")] == [pg.id, cache.id]
    assert [d.id for d in service.search("redis")] == [cache.id]
    assert service.search("gres") == []                                   # prefixes of words, not any substring
    assert len(service.search("the")) == 1                                # only filler words: they are used as given


def test_human_only_actions_stay_human_only(service):
    d = add(service, "Use PostgreSQL", actor=AGENT)
    for call in (lambda: service.reject(d.id, actor=AGENT, reason="r"), lambda: service.deprecate(d.id, actor=AGENT, reason="r"),
                 lambda: service.confirm(d.id, actor=AGENT), lambda: service.approve(d.id, actor=AGENT)):
        with pytest.raises(PolicyViolation):
            call()
