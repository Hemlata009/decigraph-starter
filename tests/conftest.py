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
