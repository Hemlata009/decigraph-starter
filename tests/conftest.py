from datetime import datetime, timezone
import pytest
from decigraph.schema import Decision, DecisionStatus, Scope

def decision(title="Decision", *, status=DecisionStatus.PROPOSED, components=None, paths=None):
    kwargs = {"title": title, "summary": f"Summary for {title}"}
    if status in (DecisionStatus.ACCEPTED, DecisionStatus.REJECTED):
        kwargs.update(decided_by="developer", decided_at=datetime.now(timezone.utc), status=status)
    else:
        kwargs["status"] = status
    kwargs["scope"] = Scope(components=components or [], paths=paths or [])
    return Decision(**kwargs)

@pytest.fixture
def make_decision():
    return decision


# --- Decision Service fixtures -------------------------------------------------
from datetime import timedelta
from itertools import count
from pathlib import Path


def repo_snapshot(root) -> dict[str, bytes]:
    """Every file under .decisions (except the generated index), for before/after comparisons."""
    base = Path(root) / ".decisions"
    return {
        p.relative_to(base).as_posix(): p.read_bytes()
        for p in sorted(base.rglob("*"))
        if p.is_file() and p.relative_to(base).as_posix() != "graph/index/graph.json"
    }


@pytest.fixture
def human():
    from decigraph.service import Actor
    return Actor.human("divyam")


@pytest.fixture
def agent():
    from decigraph.service import Actor
    return Actor.agent("claude-code")


@pytest.fixture
def service(tmp_path):
    """A service whose clock ticks one second per call, so ordering is deterministic."""
    from decigraph.service import DecisionService
    ticks = count()
    start = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    return DecisionService(tmp_path, clock=lambda: start + timedelta(seconds=next(ticks)))
