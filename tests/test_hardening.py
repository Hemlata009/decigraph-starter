"""Regression tests for defects found in review. Each test fails on the code before its fix."""
import sys
import time

import pytest
from pydantic import ValidationError

from decigraph import Decision, DecisionService, Scope, export, paths, review
from decigraph.service import Actor, InvalidAction, PolicyViolation
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
FOR_ASHA = Actor.agent("claude-code", on_behalf_of="asha@example.com")
FOR_BEN = Actor.agent("claude-code", on_behalf_of="ben@example.com")
LOOSE_AGENT = Actor.agent("claude-code")


def configure(service, text):
    (service.base_dir / "config.yaml").write_text(text, encoding="utf-8")


def propose(service, actor=ASHA, title="Use PostgreSQL", **scope):
    return service.propose(Decision(title=title, summary="S", scope=Scope(**scope)), actor=actor).decisions[0]


# ---------------------------------------------------------------- who may decide

def test_an_agent_cannot_get_around_the_approvers_list(service):
    configure(service, "approvers: [asha@example.com]\n")
    d = propose(service, actor=BEN)
    for agent in (FOR_BEN, LOOSE_AGENT):
        with pytest.raises(PolicyViolation, match="not acting for one of them"):
            service.accept(d.id, actor=agent)
    accepted = service.accept(d.id, actor=FOR_ASHA).decisions[0]          # acting for a listed approver is allowed
    assert accepted.status == "accepted" and accepted.approval.mode == "agent"
    with pytest.raises(PolicyViolation, match="not acting for one of them"):
        service.supersede(d.id, Decision(title="Other", summary="S"), actor=FOR_BEN)
    assert service.get(d.id).status == "accepted"


def test_self_approval_rule_covers_one_step_supersede_and_agents(service):
    configure(service, "allow_self_approval: false\n")
    old = propose(service, actor=ASHA, title="Use MySQL")
    service.accept(old.id, actor=BEN)
    with pytest.raises(PolicyViolation, match="have someone else accept it"):
        service.supersede(old.id, Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    mine = propose(service, actor=FOR_ASHA, title="Agent idea")
    with pytest.raises(PolicyViolation, match="their own proposals"):
        service.accept(mine.id, actor=FOR_ASHA)
    with pytest.raises(PolicyViolation, match="their own proposals"):
        service.accept(mine.id, actor=FOR_BEN)                               # the same agent in another person's session
    assert service.accept(mine.id, actor=BEN).decisions[0].status == "accepted"         # a person may


def test_one_person_cannot_fill_a_quorum_by_changing_letter_case(service):
    configure(service, "required_approvals: 2\n")
    d = propose(service, actor=BEN)
    assert Actor.human("Alice@X.com").label() == "human:alice@x.com"
    service.approve(d.id, actor=Actor.human("alice@x.com"))
    with pytest.raises(InvalidAction, match="already approved"):
        service.approve(d.id, actor=Actor.human("Alice@X.com"))
    assert service.get(d.id).status == "proposed"
    with pytest.raises(ValidationError, match="only once"):
        Decision.model_validate({**service.get(d.id).model_dump(mode="python"), "approvals": [
            {"by": "human:alice@x.com", "at": "2026-01-01T00:00:00+00:00"},
            {"by": "human:Alice@X.com", "at": "2026-01-02T00:00:00+00:00"}]})


def test_only_a_deciding_person_can_rescope_an_accepted_decision(service):
    d = propose(service, paths=["src/db"])
    service.accept(d.id, actor=ASHA)
    for agent in (FOR_ASHA, LOOSE_AGENT):
        with pytest.raises(PolicyViolation, match="Only a human may change the scope"):
            service.amend(d.id, actor=agent, scope={"paths": []})
    assert [a.decision.id for a in service.applicable("src/db/x.py")] == [d.id]      # still in force
    configure(service, "approvers: [asha@example.com]\n")
    with pytest.raises(PolicyViolation, match="not listed under approvers"):
        service.amend(d.id, actor=BEN, scope={"paths": []})
    assert service.amend(d.id, actor=ASHA, scope={"paths": ["src/store"]}).decisions[0].scope.paths == ["src/store"]


# ------------------------------------------------------------------------- paths

@pytest.mark.parametrize("pattern", ["[]", "[!]", "[z-a]", "src/[", "a/[]/b", "[[[[", "]"])
def test_odd_brackets_never_raise(pattern):
    assert paths.covers(pattern, "src/a.py") in (True, False)
    assert paths.best_match([pattern, "src"], "src/a.py") == "src"


@pytest.mark.parametrize("name", ["app/[id]/page.tsx", "app/[[...slug]]/page.tsx", "docs/what?.md", "a/*literal*/b.txt"])
def test_a_real_path_with_glob_characters_covers_itself(name):
    assert paths.covers(name, name)
    assert paths.covers(name.rsplit("/", 1)[0], name)


def test_hostile_patterns_are_matched_quickly():
    started = time.perf_counter()
    assert paths.covers("**/" * 40 + "x", "/".join("s" * 3 for _ in range(60))) is False
    assert paths.covers("*a" * 40 + "b", "a" * 200) is False
    assert paths.covers("**/" * 40 + "x", "/".join(["s"] * 60 + ["x"])) is True
    assert time.perf_counter() - started < 2


def test_scope_paths_cannot_leave_the_repository(service):
    for bad in ("../../.ssh/config", "src/../../etc/passwd", "/etc/passwd", "C:\\Windows\\system.ini"):
        with pytest.raises(ValidationError, match="must be relative to the repository"):
            Scope(paths=[bad])
    d = propose(service)
    with pytest.raises(InvalidAction, match="must be relative to the repository"):
        service.amend(d.id, actor=ASHA, scope={"paths": ["../outside"]})
    assert Scope(paths=["src/..hidden/a.py", "a..b"]).paths == ["src/..hidden/a.py", "a..b"]


# ------------------------------------------------------------------------ review

def committed(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def test_review_uses_the_common_ancestor_not_the_base_tip(git_repo, tmp_path_factory):
    service = DecisionService(git_repo)
    first = propose(service)
    service.accept(first.id, actor=ASHA)
    committed(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / "notes.md").write_text("n\n", encoding="utf-8")
    committed(git_repo, "feature work")
    git(git_repo, "checkout", "-q", "main")
    later = propose(service, title="Added on main later")
    service.amend(first.id, actor=ASHA, scope={"paths": ["src"]})
    committed(git_repo, "main moves on")
    git(git_repo, "checkout", "-q", "feature")

    full = review.review(git_repo, "main", "HEAD")
    assert (full.shallow, full.changes, full.findings) == (False, [], [])

    clone = tmp_path_factory.mktemp("shallow") / "clone"
    git(git_repo, "clone", "-q", "--depth", "1", "--branch", "feature", git_repo.as_uri(), str(clone))
    git(clone, "fetch", "-q", "--depth", "1", "origin", "+refs/heads/main:refs/remotes/origin/main")
    shallow = review.review(clone, "origin/main", "HEAD")
    assert shallow.shallow is True
    assert "History here is shallow" in review.to_markdown(shallow) and review.to_json(shallow)["shallow_history"] is True
    assert later.id in {change.decision.id for change in shallow.changes}       # the known cost of a shallow clone, now labelled


def test_review_works_when_decisions_live_in_a_subfolder(git_repo):
    project = git_repo / "services" / "billing"
    project.mkdir(parents=True)
    service = DecisionService(project)
    d = propose(service, paths=["src"])
    service.accept(d.id, actor=ASHA)
    (git_repo / "other.txt").write_text("o\n", encoding="utf-8")
    committed(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    extra = propose(service, title="Second decision")
    (project / "src").mkdir()
    (project / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
    (git_repo / "other.txt").write_text("changed\n", encoding="utf-8")
    committed(git_repo, "feature")
    for head in ("HEAD", None):
        report = review.review(project, "main", head)
        assert [f.code for f in report.findings if f.level == "error"] == []
        assert [(c.change, c.decision.id) for c in report.changes] == [("added", extra.id)]
        assert [name for name, _ in report.governed] == ["src/a.py"]              # relative to the project, nothing from outside it
    assert set(review.state_at(project, "main").decisions) == {d.id}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows file names cannot contain a newline")
def test_a_file_name_with_a_newline_does_not_derail_the_review(git_repo):
    service = DecisionService(git_repo)
    d = propose(service)
    service.accept(d.id, actor=ASHA)
    (service.decisions.storage_dir / "dec_0\nx.md").write_text("junk", encoding="utf-8")
    committed(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / "a.txt").write_text("a\n", encoding="utf-8")
    committed(git_repo, "feature")
    state = review.state_at(git_repo, "main")
    assert set(state.decisions) == {d.id} and len(state.unreadable) == 1
    report = review.review(git_repo, "main", "HEAD")
    assert report.changes == [] and not report.failed("warnings")


@pytest.mark.parametrize("bad", ["--independent", "-h", "--output=/tmp/x", "", "main branch"])
def test_refs_that_git_would_read_as_options_are_refused(git_repo, bad):
    DecisionService(git_repo)
    (git_repo / "a.txt").write_text("a\n", encoding="utf-8")
    committed(git_repo, "start")
    with pytest.raises(ValueError, match="not a usable branch or commit name"):
        review.review(git_repo, bad)
    with pytest.raises(ValueError, match="not a usable branch or commit name"):
        review.review(git_repo, "main", bad)


def test_overlapping_scope_is_information_not_a_warning(git_repo):
    service = DecisionService(git_repo)
    first = propose(service, paths=["src/db"])
    service.accept(first.id, actor=ASHA)
    committed(git_repo, "start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    second = propose(service, title="Index orders by customer", paths=["src/db/orders.py"])
    service.accept(second.id, actor=ASHA)
    report = review.review(git_repo, "main")
    assert [(f.code, f.level) for f in report.findings] == [("accepted_scope_overlap", "info")]
    assert not report.failed("warnings") and review.to_annotations(report) == ""
    text = review.to_markdown(report)
    assert "### Accepted decisions that cover the same code" in text and "### Problems" not in text
    assert text.index("Index orders by customer") < text.index("Use PostgreSQL (")      # the changed one is named first


# ------------------------------------------------------------------------ export

def test_html_export_survives_text_that_opens_a_comment_or_a_tag(tmp_path):
    service = DecisionService(tmp_path)
    nasty = "<!-- <script> </script> & " + chr(0x2028) + " end"
    service.propose(Decision(title="Odd text", summary=nasty), actor=ASHA)
    html = export.to_html(service)
    data_line = next(line for line in html.splitlines() if line.startswith("<script>window.DECIGRAPH_DATA"))
    body = data_line[len("<script>window.DECIGRAPH_DATA = "):-len(";</script>")]
    assert "<" not in body and ">" not in body and "&" not in body and chr(0x2028) not in body
    import json
    assert json.loads(body)["nodes"][0]["summary"] == nasty


def test_records_checked_out_with_windows_line_endings_still_load(service):
    d = propose(service)
    path = service.decisions.path_for(d.id)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert service.get(d.id).title == "Use PostgreSQL"
    assert service.accept(d.id, actor=ASHA).decisions[0].status == "accepted"
    assert b"\r\n" not in path.read_bytes()                                   # written back with plain newlines
