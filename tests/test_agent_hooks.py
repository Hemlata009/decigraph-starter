"""Hooks that hand decisions to a coding agent."""
import json
from decigraph import Decision, DecisionService, Scope, agent_hooks
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com")
AGENT = Actor.agent("claude-code")


def payload(repo, **extra):
    return json.dumps({"cwd": str(repo), "session_id": "s1", **extra})


def seed(repo):
    service = DecisionService(repo)
    pg = service.propose(Decision(title="Use PostgreSQL", summary="Orders live in PostgreSQL.", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(pg.id, actor=ASHA)
    cache = service.propose(Decision(title="Cache pages", summary="S"), actor=AGENT).decisions[0]
    service.accept(cache.id, actor=AGENT)
    service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=AGENT)
    return service, pg


def test_hooks_are_silent_without_decisions(git_repo, capsys, monkeypatch):
    monkeypatch.setattr(agent_hooks.tempfile, "gettempdir", lambda: str(git_repo / "tmp"))
    assert agent_hooks.run("session-start", payload(git_repo)) == 0
    assert agent_hooks.run("pre-edit", payload(git_repo, tool_input={"file_path": str(git_repo / "a.py")})) == 0
    assert agent_hooks.run("pre-edit", "not json at all") == 0
    assert capsys.readouterr().out == "" and not (git_repo / ".decisions").exists()


def test_session_start_summarises_what_is_decided(git_repo, capsys):
    seed(git_repo)
    agent_hooks.run("session-start", payload(git_repo))
    out = capsys.readouterr().out
    assert "2 accepted, 1 proposed" in out and "decisions_for_path" in out
    assert "- Use PostgreSQL (dec_" in out and "[src/db]" in out and "Adopt GraphQL" not in out
    assert "1 decision(s) were accepted by an agent" in out


def test_pre_edit_injects_governing_decisions_once_per_file(git_repo, capsys, monkeypatch):
    monkeypatch.setattr(agent_hooks.tempfile, "gettempdir", lambda: str(git_repo / "tmp"))
    service, pg = seed(git_repo)
    edit = payload(git_repo, tool_name="Edit", tool_input={"file_path": str(git_repo / "src" / "db" / "orders.py")})
    agent_hooks.run("pre-edit", edit)
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert "govern src/db/orders.py" in out["additionalContext"] and "Orders live in PostgreSQL." in out["additionalContext"]
    agent_hooks.run("pre-edit", edit)
    assert capsys.readouterr().out == ""                                   # same file, same session: no repeat
    agent_hooks.run("pre-edit", payload(git_repo, tool_input={"file_path": str(git_repo / "docs" / "x.md")}))
    assert capsys.readouterr().out == ""                                   # nothing governs it
    service.amend(pg.id, actor=ASHA, scope={"paths": ["src/db", "docs"]})
    agent_hooks.run("pre-edit", edit)
    assert "Use PostgreSQL" in capsys.readouterr().out                     # the decision changed: shown again
    agent_hooks.run("pre-edit", payload(git_repo, tool_input={"file_path": str(git_repo / ".decisions" / "config.yaml")}))
    assert "instead of editing them by hand" in capsys.readouterr().out
    agent_hooks.run("pre-edit", payload(git_repo, tool_input={"file_path": "/etc/hosts"}))
    assert capsys.readouterr().out == ""
