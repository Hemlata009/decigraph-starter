# Decision Service Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `DecisionService`, the single entry point that checks every decision/relationship action before writing, writes multi-file actions all-or-nothing, enforces human/agent approval policy, and journals every action.

**Architecture:** A new `decigraph.service` package sits on the existing repositories and `GraphValidator`. Each write action loads the graph, builds the proposed state in memory, refuses it if it adds a new validation error, then commits all files (records + one journal event) through a `UnitOfWork` with rollback, and rebuilds `graph.json`.

**Tech Stack:** Python ≥ 3.10, Pydantic v2, PyYAML, pytest. Run everything with `.venv/Scripts/python -m pytest` from the project root.

**Spec:** `docs/superpowers/specs/2026-11-18-decision-service-layer-design.md` — section 11 overrides earlier sections where they differ.

## Global Constraints

- No new runtime dependencies (only `pydantic>=2.7,<3`, `PyYAML>=6.0,<7`).
- Existing public APIs keep working; every existing test passes unchanged except `tests/test_schema.py::test_decision_schema_v11` (Task 1).
- All new models extend `decigraph.schema.StrictModel`; all timestamps are timezone-aware.
- All files are written UTF-8 with `\n` newlines; JSON is `indent=2, sort_keys=True, ensure_ascii=False` plus trailing newline (same as existing edge files).
- Build changed `Decision` objects with `Decision.model_validate({**old.model_dump(mode="python"), ...changes})`, never by attribute assignment (`validate_assignment` rejects half-applied states).
- Actor labels are `"<kind>:<id>"`, e.g. `human:divyam`, `agent:claude-code`.
- Only humans may `reject`, `deprecate`, `confirm`. Agents may `accept`/`supersede` only when `allow_agent_accept` is true (default true).
- `link`/`unlink` refuse the `supersedes` relation.
- Commit after every task (local only, never push). End commit messages with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **Malformed or unknown decision ID passed to any method** (e.g. `"abc"`) → `NotFound`, not a raw `ValueError`. (Test in Task 5.)
2. **`.decisions/config.yaml` is malformed or `allow_agent_accept` is not a boolean** → `InvalidConfig` naming the file; nothing written. (Test in Task 2.)
3. **`propose` with an ID that already exists** → `DecisionAlreadyExists`; the existing file is untouched. (Test in Task 5.)
4. **Acting on a decision in the wrong state** (accept an accepted one, confirm a human-accepted one, supersede a proposed one, link a decision to itself) → `InvalidAction`; nothing written, no journal event. (Tests in Tasks 6 and 7.)
5. **Leftover `*.tmp` files or a hand-edited journal file that will not parse** → temp files are ignored by all listings; an unparseable journal file makes `history()` raise `RepositoryUnreadable` naming it. (Tests in Tasks 3 and 8.)

## File Structure

| File | Responsibility |
|---|---|
| `src/decigraph/schema.py` (modify) | `ApprovalMode`, `Approval`, schema 1.2, accept 1.1 on read |
| `src/decigraph/graph/validation.py` (modify) | `unconfirmed_agent_decision` warning |
| `src/decigraph/graph/repository.py`, `repositories/filesystem.py` (modify) | public `path_for`, `serialize_edge` |
| `src/decigraph/service/errors.py` | `ServiceError` and subclasses |
| `src/decigraph/service/actors.py` | `Actor`, `ActorKind` |
| `src/decigraph/service/policy.py` | `DecisionPolicy` |
| `src/decigraph/service/journal.py` | `JournalEvent`, `RecordChange`, `JournalRepository` |
| `src/decigraph/service/unit_of_work.py` | `UnitOfWork` |
| `src/decigraph/service/results.py` | `ActionResult`, `RelatedDecision` |
| `src/decigraph/service/service.py` | `DecisionService` |
| `tests/test_service_*.py`, `tests/conftest.py` | tests and shared fixtures |

---

### Task 1: Decision schema 1.2 and the unconfirmed-agent warning

**Files:**
- Modify: `src/decigraph/schema.py`, `src/decigraph/graph/validation.py`, `src/decigraph/__init__.py`, `schemas/decision.schema.json`
- Test: `tests/test_schema.py`, `tests/test_graph.py`

**Interfaces:**
- Produces:
  - `SCHEMA_VERSION = "1.2"`, `READABLE_SCHEMA_VERSIONS = frozenset({"1.1", "1.2"})`
  - `class ApprovalMode(str, Enum)`: `HUMAN = "human"`, `AGENT = "agent"`
  - `class Approval(StrictModel)`: `mode: ApprovalMode`, `confirmed_by: str | None = None`, `confirmed_at: datetime | None = None`
  - `Decision.approval: Approval | None = None`
  - Validator warning code `"unconfirmed_agent_decision"` (severity `"warning"`, `decision_ids=(id,)`).

- [ ] **Step 1: Write the failing tests**

In `tests/test_schema.py` replace `test_decision_schema_v11` with:

```python
def test_decision_schema_v12():
    assert decision("A valid title").schema_version == "1.2"
    assert SCHEMA_VERSION == "1.2"

def test_schema_11_payload_loads_and_is_upgraded():
    item = Decision.model_validate({"schema_version": "1.1", "title": "Old record", "summary": "S"})
    assert item.schema_version == "1.2" and item.approval is None

def test_schema_10_payload_is_rejected():
    with pytest.raises(ValidationError):
        Decision.model_validate({"schema_version": "1.0", "title": "Old record", "summary": "S"})

def test_agent_approval_confirmation_fields_go_together():
    now = datetime.now(timezone.utc)
    Approval(mode="agent")
    Approval(mode="agent", confirmed_by="human:divyam", confirmed_at=now)
    with pytest.raises(ValidationError):
        Approval(mode="agent", confirmed_by="human:divyam")
    with pytest.raises(ValidationError):
        Approval(mode="human", confirmed_by="human:divyam", confirmed_at=now)
    with pytest.raises(ValidationError):
        Approval(mode="agent", confirmed_by="human:divyam", confirmed_at=datetime(2026, 1, 1))
```

In `tests/test_graph.py` add:

```python
def test_unconfirmed_agent_decision_is_a_warning(make_decision):
    now = datetime.now(timezone.utc)
    base = make_decision("Agent choice", status=DecisionStatus.ACCEPTED).model_dump(mode="python")
    agent = Decision.model_validate({**base, "approval": {"mode": "agent"}})
    report = GraphValidator().validate([agent], [])
    assert report.is_valid
    assert [i.code for i in report.warnings] == ["unconfirmed_agent_decision"]
    confirmed = Decision.model_validate({**base, "approval": {"mode": "agent", "confirmed_by": "human:divyam", "confirmed_at": now}})
    assert GraphValidator().validate([confirmed], []).warnings == []
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_schema.py tests/test_graph.py -q` — expected: the new tests FAIL (ImportError on `Approval`).

- [ ] **Step 3: Implement.** In `schema.py`: add the names from Interfaces; the `schema_version` validator accepts any value in `READABLE_SCHEMA_VERSIONS` and **returns `SCHEMA_VERSION`** (so a 1.1 file becomes 1.2 in memory and on its next write); `Approval` gets a model validator enforcing the both-or-neither rule, human-mode-has-none rule, and tz-aware `confirmed_at`. In `validation.py`: after the superseded check, add the warning for `status == "accepted"` with `approval.mode == "agent"` and no `confirmed_by`. Export `Approval`, `ApprovalMode` from `decigraph/__init__.py`.

- [ ] **Step 4: Regenerate the JSON schema**

```bash
.venv/Scripts/python -c "import json;from decigraph.schema import Decision;open('schemas/decision.schema.json','w',encoding='utf-8',newline='\n').write(json.dumps(Decision.model_json_schema(),indent=2,sort_keys=True)+'\n')"
```

- [ ] **Step 5: Run** `.venv/Scripts/python -m pytest -q` — expected: all pass (36 tests).

- [ ] **Step 6: Commit** — `git add -A && git commit -m "Add approval field and decision schema 1.2"`

---

### Task 2: Errors, actors and policy

**Files:**
- Create: `src/decigraph/service/__init__.py` (empty for now), `src/decigraph/service/errors.py`, `src/decigraph/service/actors.py`, `src/decigraph/service/policy.py`
- Test: `tests/test_service_policy.py`

**Interfaces:**
- Produces:
  - `errors.py`: `ServiceError(Exception)`; subclasses `NotFound`, `PolicyViolation`, `InvalidAction`, `InvalidConfig`, `GraphRuleViolation(message: str, issues: list[ValidationIssue])` (attribute `.issues`), `RepositoryUnreadable(paths: list[Path])` (attribute `.paths`; message lists every path).
  - `actors.py`: `ActorKind(str, Enum)` `HUMAN="human"`, `AGENT="agent"`; `Actor(StrictModel)` with `kind: ActorKind`, `id: str` (pattern `^[^\s:]+$`, max length 120), `label() -> str`, classmethods `Actor.human(id)`, `Actor.agent(id)`.
  - `policy.py`: `CONFIG_FILENAME = "config.yaml"`; `DecisionPolicy(StrictModel)` with `allow_agent_accept: bool = True`; `DecisionPolicy.load(base_dir: Path) -> DecisionPolicy`; `check(action: str, actor: Actor) -> None`.

- [ ] **Step 1: Write the failing tests** (`tests/test_service_policy.py`)

```python
import pytest
from pydantic import ValidationError
from decigraph.service.actors import Actor
from decigraph.service.errors import InvalidConfig, PolicyViolation
from decigraph.service.policy import DecisionPolicy

HUMAN, AGENT = Actor.human("divyam"), Actor.agent("claude-code")
EVERYONE = ["propose", "link", "unlink"]
HUMAN_ONLY = ["reject", "deprecate", "confirm"]
SWITCHED = ["accept", "supersede"]

def test_actor_label_and_id_rules():
    assert HUMAN.label() == "human:divyam" and AGENT.label() == "agent:claude-code"
    for bad in ("", "has space", "a:b"):
        with pytest.raises(ValidationError):
            Actor.human(bad)

def test_default_policy_permissions():
    policy = DecisionPolicy()
    for action in EVERYONE + HUMAN_ONLY + SWITCHED:
        policy.check(action, HUMAN)
    for action in EVERYONE + SWITCHED:
        policy.check(action, AGENT)
    for action in HUMAN_ONLY:
        with pytest.raises(PolicyViolation):
            policy.check(action, AGENT)

def test_agent_accept_can_be_switched_off():
    policy = DecisionPolicy(allow_agent_accept=False)
    for action in SWITCHED:
        policy.check(action, HUMAN)
        with pytest.raises(PolicyViolation):
            policy.check(action, AGENT)

def test_unknown_action_is_a_programming_error():
    with pytest.raises(ValueError):
        DecisionPolicy().check("explode", HUMAN)

def test_load_defaults_when_file_or_key_missing(tmp_path):
    assert DecisionPolicy.load(tmp_path).allow_agent_accept is True
    (tmp_path / "config.yaml").write_text("", encoding="utf-8")
    assert DecisionPolicy.load(tmp_path).allow_agent_accept is True

def test_load_reads_switch(tmp_path):
    (tmp_path / "config.yaml").write_text("allow_agent_accept: false\n", encoding="utf-8")
    assert DecisionPolicy.load(tmp_path).allow_agent_accept is False

@pytest.mark.parametrize("text", ["allow_agent_accept: maybe\n", "- a list\n", "a: [unclosed\n", "unknown_key: 1\n"])
def test_bad_config_raises_invalid_config(tmp_path, text):
    (tmp_path / "config.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(InvalidConfig, match="config.yaml"):
        DecisionPolicy.load(tmp_path)
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_service_policy.py -q` — expected: FAIL (module not found).
- [ ] **Step 3: Implement** the three modules per Interfaces. `load` treats `base_dir` as the `.decisions` directory; strict booleans (`"maybe"` and `1` are not accepted — use `StrictBool`).
- [ ] **Step 4: Run** the same command — expected: PASS.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "Add service errors, actors and approval policy"`

---

### Task 3: Journal

**Files:**
- Create: `src/decigraph/service/journal.py`
- Test: `tests/test_service_journal.py`

**Interfaces:**
- Consumes: `Actor` (Task 2), `RepositoryUnreadable` (Task 2).
- Produces:
  - `RecordChange(StrictModel)`: `record_id: str`, `kind: Literal["decision", "edge"]`, `change: Literal["created", "updated", "deleted"]`, `before_revision: int | None = None`, `after_revision: int | None = None`, `before_status: str | None = None`, `after_status: str | None = None`.
  - `JournalEvent(StrictModel)`: `schema_version: str = "1.0"`, `event_id: str` (default `evt_<uuid4 hex>`, pattern `^evt_[0-9a-f]{32}$`), `timestamp: datetime` (tz-aware, required), `actor: Actor`, `action: str`, `decision_ids: list[str] = []`, `edge_ids: list[str] = []`, `changes: list[RecordChange] = []`, `note: str = ""`.
  - `serialize_event(event: JournalEvent) -> str`
  - `JournalRepository(base_dir: Path)`: attribute `storage_dir = base_dir / "journal"` (created on init); `path_for(event) -> Path`; `list_all() -> list[JournalEvent]` (file-name order, i.e. oldest first; raises `RepositoryUnreadable` listing every unparseable file).
  - File name: `<UTC timestamp as %Y%m%dT%H%M%S%fZ>_<event_id without "evt_">.json`.

- [ ] **Step 1: Write the failing tests**

```python
from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError
from decigraph.service.actors import Actor
from decigraph.service.errors import RepositoryUnreadable
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event

T0 = datetime(2026, 11, 18, 9, 30, 0, 123456, tzinfo=timezone.utc)

def event(ts=T0, action="propose"):
    return JournalEvent(timestamp=ts, actor=Actor.agent("claude-code"), action=action,
                        decision_ids=["dec_" + "a" * 32],
                        changes=[RecordChange(record_id="dec_" + "a" * 32, kind="decision", change="created", after_revision=1, after_status="proposed")])

def test_file_name_sorts_by_time_and_uses_event_id(tmp_path):
    repo, e = JournalRepository(tmp_path), event()
    assert repo.path_for(e).name == f"20261118T093000123456Z_{e.event_id[4:]}.json"
    assert repo.path_for(e).parent == tmp_path / "journal"

def test_file_name_uses_utc(tmp_path):
    ist = timezone(timedelta(hours=5, minutes=30))
    e = event(ts=T0.astimezone(ist))
    assert JournalRepository(tmp_path).path_for(e).name.startswith("20261118T093000123456Z_")

def test_round_trip_and_order(tmp_path):
    repo = JournalRepository(tmp_path)
    later, earlier = event(T0 + timedelta(seconds=1), "accept"), event(T0)
    for e in (later, earlier):
        repo.path_for(e).write_text(serialize_event(e), encoding="utf-8")
    (repo.storage_dir / ".uow.leftover.tmp").write_text("junk", encoding="utf-8")
    assert repo.list_all() == [earlier, later]

def test_naive_timestamp_rejected():
    with pytest.raises(ValidationError):
        event(ts=datetime(2026, 1, 1))

def test_unparseable_files_are_all_reported(tmp_path):
    repo = JournalRepository(tmp_path)
    bad1, bad2 = repo.storage_dir / "20260101T000000000000Z_x.json", repo.storage_dir / "20260102T000000000000Z_y.json"
    bad1.write_text("<<<<<<< HEAD", encoding="utf-8"); bad2.write_text("{}", encoding="utf-8")
    with pytest.raises(RepositoryUnreadable) as info:
        repo.list_all()
    assert set(info.value.paths) == {bad1, bad2}
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_service_journal.py -q` — expected: FAIL (module not found).
- [ ] **Step 3: Implement** per Interfaces. `list_all` globs `*.json` in `storage_dir`.
- [ ] **Step 4: Run** — expected: PASS.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "Add append-only journal models and repository"`

---

### Task 4: Unit of work

**Files:**
- Create: `src/decigraph/service/unit_of_work.py`
- Modify: `.gitignore` (add line `.decisions/**/*.tmp`)
- Test: `tests/test_service_unit_of_work.py`

**Interfaces:**
- Produces: `UnitOfWork()` with `write(path: Path, content: str) -> None`, `delete(path: Path) -> None`, `commit() -> None`. Nothing touches disk before `commit()`. `commit()` on an empty unit is a no-op. A unit cannot be committed twice (`RuntimeError`).

- [ ] **Step 1: Write the failing tests**

```python
import os
import pytest
from decigraph.service import unit_of_work as uow_module
from decigraph.service.unit_of_work import UnitOfWork

def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

def test_nothing_written_before_commit(tmp_path):
    uow = UnitOfWork(); uow.write(tmp_path / "a.txt", "A")
    assert snapshot(tmp_path) == {}

def test_commit_creates_overwrites_and_deletes(tmp_path):
    (tmp_path / "old.txt").write_text("old", encoding="utf-8")
    (tmp_path / "gone.txt").write_text("bye", encoding="utf-8")
    uow = UnitOfWork()
    uow.write(tmp_path / "sub" / "new.txt", "new\n"); uow.write(tmp_path / "old.txt", "updated\n"); uow.delete(tmp_path / "gone.txt")
    uow.commit()
    assert snapshot(tmp_path) == {"old.txt": b"updated\n", "sub/new.txt": b"new\n"}

@pytest.mark.parametrize("fail_on_call", [1, 2, 3])
def test_failure_mid_commit_restores_everything(tmp_path, monkeypatch, fail_on_call):
    (tmp_path / "old.txt").write_text("old", encoding="utf-8")
    (tmp_path / "gone.txt").write_text("bye", encoding="utf-8")
    before = snapshot(tmp_path)
    real, calls = os.replace, {"n": 0}
    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == fail_on_call:
            raise OSError("disk full")
        return real(src, dst)
    uow = UnitOfWork()
    uow.write(tmp_path / "new1.txt", "1"); uow.write(tmp_path / "old.txt", "updated"); uow.write(tmp_path / "new2.txt", "2"); uow.delete(tmp_path / "gone.txt")
    monkeypatch.setattr(uow_module.os, "replace", flaky)
    with pytest.raises(OSError, match="disk full"):
        uow.commit()
    monkeypatch.setattr(uow_module.os, "replace", real)
    assert snapshot(tmp_path) == before

def test_deleting_a_missing_file_fails_and_rolls_back(tmp_path):
    uow = UnitOfWork(); uow.write(tmp_path / "a.txt", "A"); uow.delete(tmp_path / "missing.txt")
    with pytest.raises(FileNotFoundError):
        uow.commit()
    assert snapshot(tmp_path) == {}

def test_commit_twice_is_an_error(tmp_path):
    uow = UnitOfWork(); uow.commit()
    with pytest.raises(RuntimeError):
        uow.commit()
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_service_unit_of_work.py -q` — expected: FAIL.

- [ ] **Step 3: Implement `commit()`** with this algorithm (spec 7.6). All temp/backup files live in the target's directory, are named `.uow.<random>.tmp`, and are written UTF-8, `newline="\n"`, with `flush` + `os.fsync`:
  1. Check every delete target exists (else `FileNotFoundError`, nothing touched).
  2. Stage: create parent dirs; write each new content to a temp file.
  3. Back up: copy each existing write-target and each delete-target to a backup temp file (`shutil.copy2`).
  4. Apply: `os.replace(temp, target)` for each write, in the order added; then remove delete targets.
  5. On any exception in 2–4: for every target already applied, restore it with the **un-patched** restore path `shutil.copy2(backup, target)` if it had a backup, else unlink it; remove all temp and backup files; re-raise. (Restoring must not go through `os.replace`, so the rollback still works while the failing call is failing.)
  6. On success remove backups.

  Directories created in step 2 may remain after rollback; the tests compare files only.

- [ ] **Step 4: Run** — expected: PASS.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "Add all-or-nothing unit of work for file writes"`

---

### Task 5: Service core — loading, checking, propose, get

**Files:**
- Create: `src/decigraph/service/results.py`, `src/decigraph/service/service.py`
- Modify: `src/decigraph/service/__init__.py`, `src/decigraph/__init__.py`, `src/decigraph/graph/repository.py`, `src/decigraph/repositories/filesystem.py`, `tests/conftest.py`
- Test: `tests/test_service_core.py`

**Interfaces:**
- Consumes: everything from Tasks 1–4; existing `MarkdownDecisionRepository`, `JSONEdgeRepository`, `GraphBuilder`, `GraphValidator`, `render_markdown`.
- Produces:
  - `MarkdownDecisionRepository.path_for(decision_id) -> Path` and `JSONEdgeRepository.path_for(edge_id) -> Path` (public aliases of `_path_for`); `serialize_edge(edge: Edge) -> str` in `graph/repository.py`, used by `_write_atomic` too.
  - `results.py` (frozen dataclasses):
    - `ActionResult(action: str, decisions: list[Decision], edges: list[Edge], removed_edges: list[str], event: JournalEvent | None, warnings: list[ValidationIssue])`
    - `RelatedDecision(decision: Decision, edge: Edge, relation: str, direction: str, label: str)`
  - `DecisionService(repository_root, *, directory_name=".decisions", clock: Callable[[], datetime] = utc_now)` with attributes `decisions`, `edges`, `journal`, `base_dir`.
  - `propose(decision: Decision, *, actor: Actor) -> ActionResult`, `get(decision_id: str) -> Decision`.
  - Private helpers later tasks rely on:
    - `_load() -> tuple[list[Decision], list[Edge]]` — reads every `dec_*.md` / `edge_*.json` individually, collects every file that fails to parse, raises `RepositoryUnreadable(paths)` if any.
    - `_require(decisions: list[Decision], decision_id: str) -> Decision` — `NotFound` if absent or the ID is malformed.
    - `_apply(action: str, actor: Actor, *, before: tuple[list[Decision], list[Edge]], put_decisions: list[Decision] = (), put_edges: list[Edge] = (), remove_edges: list[Edge] = (), note: str = "") -> ActionResult` — the one write path (below).
  - `decigraph.service` exports `DecisionService`, `Actor`, `ActorKind`, `DecisionPolicy`, `ActionResult`, `RelatedDecision`, `JournalEvent`, `RecordChange`, and all errors. `decigraph` re-exports `DecisionService`, `Actor`.
  - `tests/conftest.py` fixtures: `human` → `Actor.human("divyam")`; `agent` → `Actor.agent("claude-code")`; `service(tmp_path)` → `DecisionService(tmp_path, clock=<ticking clock: 2026-11-18T10:00:00Z plus one second per call>)` (a ticking clock keeps `updated_at` ordering deterministic on Windows); helper `repo_snapshot(root) -> dict[str, bytes]` (all files under `root/.decisions` except `graph/index/graph.json`).

**`_apply` algorithm (spec 7.5 + 7.6):**
1. `after_decisions` / `after_edges` = `before` with `put_*` replacing-or-adding by ID and `remove_edges` removed.
2. `before_report = GraphValidator().validate(*before)`, `after_report = validate(after...)`. Key = `(code, decision_ids, edge_id)`. If any after-error key is not among before-error keys → raise `GraphRuleViolation(issues=<those errors>)`.
3. `warnings` = after-warnings whose key is not among before-warnings.
4. Build one `JournalEvent(timestamp=clock(), actor, action, decision_ids, edge_ids, changes, note)`; a `RecordChange` per put/removed record (`created` when the ID was not in `before`; edges carry no revision/status).
5. One `UnitOfWork`: write each put decision (`render_markdown`) and edge (`serialize_edge`) to its `path_for`, delete removed edges, write the event to `journal.path_for(event)`; `commit()`.
6. `GraphBuilder(...).build()`; return `ActionResult`.

Every public write method runs inside `self._lock` (`threading.RLock`) and starts with `DecisionPolicy.load(self.base_dir).check(action, actor)` then `self._load()`.

- [ ] **Step 1: Write the failing tests** (`tests/test_service_core.py`)

```python
from datetime import datetime, timezone
import pytest
from decigraph import Decision, DecisionService, Edge, JSONEdgeRepository, RelationType
from decigraph.repositories.errors import DecisionAlreadyExists
from decigraph.service import NotFound, PolicyViolation, RepositoryUnreadable
from conftest import repo_snapshot

T0 = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)

def test_propose_forces_proposed_and_records_actor(tmp_path, make_decision, agent):
    service = DecisionService(tmp_path, clock=lambda: T0)
    result = service.propose(make_decision("Use PostgreSQL"), actor=agent)
    saved = result.decisions[0]
    assert (saved.status, saved.revision, saved.proposed_by) == ("proposed", 1, "agent:claude-code")
    assert saved.created_at == saved.updated_at == T0 and saved.approval is None
    assert service.get(saved.id) == saved
    assert result.action == "propose" and result.edges == [] and result.warnings == []

def test_propose_ignores_incoming_status(service, make_decision, human):
    from decigraph import DecisionStatus
    saved = service.propose(make_decision("Pre-accepted", status=DecisionStatus.ACCEPTED), actor=human).decisions[0]
    assert saved.status == "proposed" and saved.decided_by is None and saved.decided_at is None

def test_propose_writes_one_journal_event_and_index(tmp_path, make_decision, human):
    service = DecisionService(tmp_path, clock=lambda: T0)
    result = service.propose(make_decision("Use PostgreSQL"), actor=human)
    events = service.journal.list_all()
    assert events == [result.event]
    assert (events[0].action, events[0].actor.label(), events[0].timestamp) == ("propose", "human:divyam", T0)
    change = events[0].changes[0]
    assert (change.kind, change.change, change.before_revision, change.after_revision, change.after_status) == ("decision", "created", None, 1, "proposed")
    assert (tmp_path / ".decisions" / "graph" / "index" / "graph.json").exists()

def test_propose_existing_id_is_refused_and_changes_nothing(service, make_decision, human):
    first = service.propose(make_decision("Use PostgreSQL"), actor=human).decisions[0]
    before = repo_snapshot(service.repository_root)
    clash = Decision(id=first.id, title="Something else", summary="S")
    with pytest.raises(DecisionAlreadyExists):
        service.propose(clash, actor=human)
    assert repo_snapshot(service.repository_root) == before

@pytest.mark.parametrize("bad_id", ["abc", "", "dec_" + "f" * 32, "../../etc/passwd"])
def test_get_unknown_or_malformed_id_is_not_found(service, bad_id):
    with pytest.raises(NotFound):
        service.get(bad_id)

def test_preexisting_dangling_edge_does_not_block_propose(service, make_decision, human):
    a = service.propose(make_decision("A"), actor=human).decisions[0]
    ghost = "dec_" + "0" * 32
    JSONEdgeRepository(service.repository_root).create(Edge.create(a.id, RelationType.RELATED_TO, ghost))
    assert service.propose(make_decision("B"), actor=human).decisions[0].title == "B"

def test_unreadable_files_block_writes_and_reads_and_are_all_named(service, make_decision, human):
    service.propose(make_decision("A"), actor=human)
    bad_dec = service.decisions.storage_dir / ("dec_" + "1" * 32 + ".md")
    bad_edge = service.edges.storage_dir / ("edge_" + "2" * 32 + ".json")
    bad_dec.write_text("<<<<<<< HEAD\n", encoding="utf-8"); bad_edge.write_text("not json", encoding="utf-8")
    before = repo_snapshot(service.repository_root)
    with pytest.raises(RepositoryUnreadable) as info:
        service.propose(make_decision("B"), actor=human)
    assert set(info.value.paths) == {bad_dec, bad_edge}
    assert repo_snapshot(service.repository_root) == before
    with pytest.raises(RepositoryUnreadable):
        service.get("dec_" + "1" * 32)

def test_schema_11_file_is_saved_as_12_on_next_write(service, make_decision, human):
    saved = service.propose(make_decision("Old"), actor=human).decisions[0]
    path = service.decisions.path_for(saved.id)
    path.write_text(path.read_text(encoding="utf-8").replace("schema_version: '1.2'", "schema_version: '1.1'"), encoding="utf-8")
    assert "schema_version: '1.1'" in path.read_text(encoding="utf-8")
    service.accept(saved.id, actor=human)          # implemented in Task 6; mark xfail until then
    assert "schema_version: '1.2'" in path.read_text(encoding="utf-8")

def test_failed_commit_leaves_repository_unchanged(service, make_decision, human, monkeypatch):
    service.propose(make_decision("A"), actor=human)
    before = repo_snapshot(service.repository_root)
    from decigraph.service import unit_of_work as m
    real, calls = m.os.replace, {"n": 0}
    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2: raise OSError("disk full")
        return real(src, dst)
    monkeypatch.setattr(m.os, "replace", flaky)
    with pytest.raises(OSError):
        service.propose(make_decision("B"), actor=human)
    monkeypatch.setattr(m.os, "replace", real)
    assert repo_snapshot(service.repository_root) == before
```

Mark `test_schema_11_file_is_saved_as_12_on_next_write` with `@pytest.mark.xfail(strict=True, reason="accept arrives in Task 6")`; Task 6 removes the marker.

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_service_core.py -q` — expected: FAIL (import errors).
- [ ] **Step 3: Implement** per Interfaces. `propose` rebuilds the input with `status="proposed"`, `revision=1`, `proposed_by=actor.label()`, `decided_by=None`, `decided_at=None`, `approval=None`, `created_at=updated_at=clock()`; raises `DecisionAlreadyExists` when the ID is already loaded. `get` maps a malformed ID (`ValueError`) and a missing file to `NotFound`, and a corrupt file anywhere in the repository to `RepositoryUnreadable` (call `_load()`).
- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest -q` — expected: all pass, 1 xfailed.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "Add DecisionService core with propose and checked writes"`

---

### Task 6: Lifecycle — accept, reject, deprecate, confirm

**Files:**
- Modify: `src/decigraph/service/service.py`, `tests/test_service_core.py` (remove the xfail marker)
- Test: `tests/test_service_lifecycle.py`

**Interfaces:**
- Consumes: `_load`, `_require`, `_apply` (Task 5).
- Produces:
  - `accept(decision_id, *, actor, expected_revision: int | None = None, note: str = "") -> ActionResult`
  - `reject(decision_id, *, actor, reason: str, expected_revision: int | None = None) -> ActionResult`
  - `deprecate(decision_id, *, actor, reason: str, expected_revision: int | None = None) -> ActionResult`
  - `confirm(decision_id, *, actor) -> ActionResult`
  - Private `_revise(current: Decision, **changes) -> Decision` — returns a validated copy with `revision + 1`, `updated_at = clock()`, `schema_version = SCHEMA_VERSION`.

Rules (each violation raises `InvalidAction`, writes nothing):

| Action | Allowed from status | Sets |
|---|---|---|
| accept | `proposed` | `status=accepted`, `decided_by=label`, `decided_at=clock()`, `approval={mode: actor.kind}` |
| reject | `proposed` | `status=rejected`, `decided_by`, `decided_at`, `approval={mode: human}`; `reason` required non-blank |
| deprecate | `proposed`, `accepted`, `rejected` | `status=deprecated`; `reason` required non-blank |
| confirm | `accepted` with `approval.mode == agent` and no `confirmed_by` | `approval.confirmed_by=label`, `approval.confirmed_at=clock()` |

`reason`/`note` go into the journal event's `note`. `expected_revision`, when given and different from the current revision, raises `RevisionConflict` (from `decigraph.repositories.errors`). Order of checks: policy → load → `_require` → revision → state.

- [ ] **Step 1: Write the failing tests** (`tests/test_service_lifecycle.py`)

```python
from datetime import datetime, timedelta, timezone
import pytest
from decigraph import DecisionService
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
    assert clocked.validate().warnings == []          # validate() arrives in Task 8; use GraphValidator directly until then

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
    r = clocked.reject(proposed(clocked, make_decision, human, "A").id, actor=human, reason="too costly")
    assert (r.decisions[0].status, r.decisions[0].approval.mode, r.event.note) == ("rejected", "human", "too costly")
    d = proposed(clocked, make_decision, human, "B"); clocked.accept(d.id, actor=human)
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

def test_expected_revision_and_unknown_id(clocked, make_decision, human):
    d = proposed(clocked, make_decision, human)
    with pytest.raises(RevisionConflict):
        clocked.accept(d.id, actor=human, expected_revision=7)
    assert clocked.accept(d.id, actor=human, expected_revision=1).decisions[0].revision == 2
    with pytest.raises(NotFound):
        clocked.accept("dec_" + "f" * 32, actor=human)
```

In `test_agent_accept_is_marked_and_warned_until_confirmed`, write the last assertion as `GraphValidator().validate(*clocked._load()).warnings == []` (Task 8 adds `validate()`).

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_service_lifecycle.py -q` — expected: FAIL (`AttributeError: accept`).
- [ ] **Step 3: Implement** the four methods and `_revise` per the rules table; each ends in `_apply(action, actor, before=..., put_decisions=[revised], note=...)`. Remove the xfail marker in `tests/test_service_core.py`.
- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest -q` — expected: all pass, 0 xfailed.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "Add accept, reject, deprecate and confirm actions"`

---

### Task 7: Relationships — link, unlink, supersede

**Files:**
- Modify: `src/decigraph/service/service.py`
- Test: `tests/test_service_relationships.py`

**Interfaces:**
- Consumes: `_load`, `_require`, `_revise`, `_apply`; `Edge`, `GraphValidator.would_create_cycle`.
- Produces:
  - `link(source_id, relation: RelationType | str, target_id, *, actor, note: str = "") -> ActionResult`
  - `unlink(source_id, relation: RelationType | str, target_id, *, actor) -> ActionResult`
  - `supersede(old_id, new: Decision, *, actor, note: str = "") -> ActionResult` — `decisions == [new_saved, old_saved]`, `edges == [edge]`.

Rules:
- **link:** unknown relation string → `InvalidAction`; relation `supersedes` → `InvalidAction` (message points to `supersede()`); both endpoints must exist (`NotFound`); same endpoint twice → `InvalidAction`. Edge is `Edge(source_id, relation, target_id, note=note, created_by=actor.label(), created_at=clock())`. If an edge with that `edge_id` already exists → return `ActionResult(action="link", decisions=[], edges=[existing], removed_edges=[], event=None, warnings=[])` and write nothing (policy check still ran). Before `_apply`, call `GraphValidator().would_create_cycle(existing_edges, edge)`; if it returns a path, raise `GraphRuleViolation(issues=[ValidationIssue(code=f"{relation}_cycle", severity="error", message=..., decision_ids=tuple(path[:-1]), cycle_path=tuple(path))])`.
- **unlink:** `supersedes` → `InvalidAction`; compute the edge ID via `Edge.create(...)` (so undirected order does not matter); no such edge → `NotFound`; `_apply(..., remove_edges=[edge])`; result `removed_edges == [edge_id]`.
- **supersede:** policy action `"supersede"`; old must exist (`NotFound`) and be `accepted` (`InvalidAction`); `new.id` must not exist (`DecisionAlreadyExists`) and must differ from `old_id`. New is saved like `propose` + `accept` in one step: `revision=1`, `status=accepted`, `proposed_by=decided_by=label`, `decided_at=created_at=updated_at=clock()`, `approval={mode: actor.kind}`. Edge `new supersedes old` with `created_by`/`created_at`. Old → `_revise(old, status="superseded")`. Run `would_create_cycle` as for `link`. One `_apply("supersede", ..., put_decisions=[new, old], put_edges=[edge], note=note)`.

- [ ] **Step 1: Write the failing tests** (`tests/test_service_relationships.py`)

```python
import pytest
from decigraph import Decision, GraphValidator, RelationType
from decigraph.repositories.errors import DecisionAlreadyExists
from decigraph.service import GraphRuleViolation, InvalidAction, NotFound, PolicyViolation
from conftest import repo_snapshot

def accepted(service, make_decision, human, title):
    d = service.propose(make_decision(title), actor=human).decisions[0]
    return service.accept(d.id, actor=human).decisions[0]

def test_link_creates_edge_with_actor_and_journal(service, make_decision, human, agent):
    a, b = (service.propose(make_decision(t), actor=human).decisions[0] for t in "AB")
    result = service.link(a.id, "depends_on", b.id, actor=agent, note="needs auth")
    edge = result.edges[0]
    assert (edge.source_id, edge.relation, edge.target_id, edge.created_by, edge.note) == (a.id, RelationType.DEPENDS_ON, b.id, "agent:claude-code", "needs auth")
    assert edge.created_at is not None and service.edges.get(edge.edge_id) == edge
    c = result.event.changes[0]
    assert (c.kind, c.change, c.before_revision, c.after_revision, c.before_status, c.after_status) == ("edge", "created", None, None, None, None)
    assert result.event.edge_ids == [edge.edge_id] and sorted(result.event.decision_ids) == sorted([a.id, b.id])

def test_link_is_idempotent_and_order_free_for_undirected(service, make_decision, human):
    a, b = (service.propose(make_decision(t), actor=human).decisions[0] for t in "AB")
    first = service.link(a.id, "conflicts_with", b.id, actor=human)
    events = len(service.journal.list_all())
    again = service.link(b.id, RelationType.CONFLICTS_WITH, a.id, actor=human, note="different note")
    assert again.event is None and again.edges == first.edges
    assert len(service.journal.list_all()) == events

def test_link_refuses_cycle_with_path_and_writes_nothing(service, make_decision, human):
    a, b, c = (service.propose(make_decision(t), actor=human).decisions[0] for t in "ABC")
    service.link(a.id, "depends_on", b.id, actor=human); service.link(b.id, "depends_on", c.id, actor=human)
    before = repo_snapshot(service.repository_root)
    with pytest.raises(GraphRuleViolation) as info:
        service.link(c.id, "depends_on", a.id, actor=human)
    assert info.value.issues[0].code == "depends_on_cycle"
    assert info.value.issues[0].cycle_path == (c.id, a.id, b.id, c.id)
    assert repo_snapshot(service.repository_root) == before

def test_second_cycle_is_refused_even_when_one_already_exists(service, make_decision, human):
    from decigraph import Edge
    a, b, c, d = (service.propose(make_decision(t), actor=human).decisions[0] for t in "ABCD")
    for s, t in ((a, b), (b, a)):                      # pre-existing cycle written behind the service's back
        service.edges.create(Edge.create(s.id, "depends_on", t.id))
    service.link(c.id, "depends_on", d.id, actor=human)
    with pytest.raises(GraphRuleViolation):
        service.link(d.id, "depends_on", c.id, actor=human)

def test_cycles_allowed_for_undirected_relations(service, make_decision, human):
    a, b, c = (service.propose(make_decision(t), actor=human).decisions[0] for t in "ABC")
    for s, t in ((a, b), (b, c), (c, a)):
        service.link(s.id, "related_to", t.id, actor=human)

def test_link_input_errors(service, make_decision, human):
    a, b = (service.propose(make_decision(t), actor=human).decisions[0] for t in "AB")
    with pytest.raises(InvalidAction, match="supersede"):
        service.link(a.id, "supersedes", b.id, actor=human)
    with pytest.raises(InvalidAction):
        service.link(a.id, "blocks", b.id, actor=human)
    with pytest.raises(InvalidAction):
        service.link(a.id, "related_to", a.id, actor=human)
    with pytest.raises(NotFound):
        service.link(a.id, "related_to", "dec_" + "f" * 32, actor=human)
    with pytest.raises(NotFound):
        service.link("nonsense", "related_to", b.id, actor=human)

def test_unlink(service, make_decision, human, agent):
    a, b = (service.propose(make_decision(t), actor=human).decisions[0] for t in "AB")
    edge = service.link(a.id, "related_to", b.id, actor=human).edges[0]
    result = service.unlink(b.id, "related_to", a.id, actor=agent)
    assert result.removed_edges == [edge.edge_id] and service.edges.get(edge.edge_id) is None
    assert result.event.changes[0].change == "deleted"
    with pytest.raises(NotFound):
        service.unlink(a.id, "related_to", b.id, actor=human)
    with pytest.raises(InvalidAction):
        service.unlink(a.id, "supersedes", b.id, actor=human)

def test_supersede_writes_three_records_and_one_event(service, make_decision, human):
    old = accepted(service, make_decision, human, "Use MySQL")
    events_before = len(service.journal.list_all())
    result = service.supersede(old.id, make_decision("Use PostgreSQL"), actor=human, note="scaling")
    new, old_after = result.decisions
    edge = result.edges[0]
    assert (new.status, new.revision, new.decided_by, new.approval.mode) == ("accepted", 1, "human:divyam", "human")
    assert (old_after.status, old_after.revision) == ("superseded", old.revision + 1)
    assert (edge.source_id, edge.relation, edge.target_id) == (new.id, RelationType.SUPERSEDES, old.id)
    events = service.journal.list_all()
    assert len(events) == events_before + 1 and events[-1].action == "supersede" and events[-1].note == "scaling"
    assert sorted((c.kind, c.change) for c in events[-1].changes) == [("decision", "created"), ("decision", "updated"), ("edge", "created")]
    assert GraphValidator().validate(*service._load()).errors == []

def test_supersede_by_agent_follows_the_switch(service, make_decision, human, agent):
    old = accepted(service, make_decision, human, "Use MySQL")
    (service.base_dir / "config.yaml").write_text("allow_agent_accept: false\n", encoding="utf-8")
    with pytest.raises(PolicyViolation):
        service.supersede(old.id, make_decision("Use PostgreSQL"), actor=agent)
    (service.base_dir / "config.yaml").write_text("allow_agent_accept: true\n", encoding="utf-8")
    result = service.supersede(old.id, make_decision("Use PostgreSQL"), actor=agent)
    assert result.decisions[0].approval.mode == "agent"
    assert [w.code for w in result.warnings] == ["unconfirmed_agent_decision"]

def test_supersede_wrong_state_or_ids(service, make_decision, human):
    prop = service.propose(make_decision("Only proposed"), actor=human).decisions[0]
    old = accepted(service, make_decision, human, "Use MySQL")
    before = repo_snapshot(service.repository_root)
    with pytest.raises(InvalidAction):
        service.supersede(prop.id, make_decision("New"), actor=human)
    with pytest.raises(NotFound):
        service.supersede("dec_" + "f" * 32, make_decision("New"), actor=human)
    with pytest.raises(DecisionAlreadyExists):
        service.supersede(old.id, Decision(id=prop.id, title="Reused id", summary="S"), actor=human)
    assert repo_snapshot(service.repository_root) == before

def test_supersede_failure_mid_commit_restores_everything(service, make_decision, human, monkeypatch):
    old = accepted(service, make_decision, human, "Use MySQL")
    before = repo_snapshot(service.repository_root)
    from decigraph.service import unit_of_work as m
    real, calls = m.os.replace, {"n": 0}
    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 3: raise OSError("disk full")
        return real(src, dst)
    monkeypatch.setattr(m.os, "replace", flaky)
    with pytest.raises(OSError):
        service.supersede(old.id, make_decision("Use PostgreSQL"), actor=human)
    monkeypatch.setattr(m.os, "replace", real)
    assert repo_snapshot(service.repository_root) == before
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_service_relationships.py -q` — expected: FAIL (`AttributeError: link`).
- [ ] **Step 3: Implement** the three methods per the rules.
- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest -q` — expected: all pass.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "Add link, unlink and atomic supersede actions"`

---

### Task 8: Reads — search, related, history, validate — and docs

**Files:**
- Modify: `src/decigraph/service/service.py`, `README.md`
- Test: `tests/test_service_reads.py`

**Interfaces:**
- Consumes: `_load`, `_require`; `DecisionQuery`; `relationship_spec`.
- Produces:
  - `search(text: str | None = None, query: DecisionQuery | None = None) -> list[Decision]`
  - `related(decision_id, *, relation: RelationType | str | None = None, direction: str = "both") -> list[RelatedDecision]`
  - `history(decision_id) -> list[JournalEvent]`
  - `validate() -> ValidationReport`

Rules:
- Reads write no journal event and no files. All four call `_load()` first, so unreadable files raise `RepositoryUnreadable`.
- **search:** apply `DecisionQuery` filters with the same semantics as `MarkdownDecisionRepository.list` (statuses, all tags, component, path prefix either way), then the text filter (case-insensitive substring over `title`, `summary`, `context`, `rationale`; blank/`None` text matches everything), sort by `updated_at` descending, then cut to `query.limit` (default 100).
- **related:** `direction` ∈ `{"outgoing", "incoming", "both"}` else `ValueError`; unknown ID → `NotFound`. For a directed edge: `direction="outgoing"`, `label=<relation>` when the decision is the source; `direction="incoming"`, `label=<reverse_query>` when it is the target. For an undirected edge: reported `direction="undirected"`, `label=<relation>`, and it matches every `direction` filter. Edges whose other endpoint does not exist are skipped. Sorted by `(relation, other decision id)`.
- **history:** unknown ID → `NotFound`; events whose `decision_ids` contain the ID, oldest first.
- **validate:** `GraphValidator().validate(*self._load())`.

- [ ] **Step 1: Write the failing tests** (`tests/test_service_reads.py`)

```python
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
    assert [d.id for d in service.search("postgresql")] == [redis.id, pg.id]          # newest first
    assert [d.id for d in service.search("postgresql", DecisionQuery(component="api"))] == [redis.id]
    assert [d.id for d in service.search(query=DecisionQuery(tags=["db", "cache"]))] == [redis.id]
    assert {d.id for d in service.search()} == {pg.id, redis.id, kafka.id}
    assert {d.id for d in service.search("   ")} == {pg.id, redis.id, kafka.id}
    assert service.search("no such words") == []
    assert len(service.search(query=DecisionQuery(limit=2))) == 2

def test_search_limit_applies_after_text_filter(service, human):
    target = add(service, human, "Needle decision")
    for i in range(3):
        add(service, human, f"Filler {i}")
    assert [d.id for d in service.search("needle", DecisionQuery(limit=1))] == [target.id]

def test_search_by_status(service, human):
    a = add(service, human, "A title"); add(service, human, "B title")
    service.accept(a.id, actor=human)
    assert [d.id for d in service.search(query=DecisionQuery(statuses={"accepted"}))] == [a.id]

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
    with pytest.raises(NotFound):
        service.related("dec_" + "f" * 32)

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
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_service_reads.py -q` — expected: FAIL (`AttributeError: search`).
- [ ] **Step 3: Implement** the four methods per the rules. In `tests/test_service_lifecycle.py`, change the `_load()`-based assertion to `clocked.validate().warnings == []`.
- [ ] **Step 4: Update `README.md`:** add a "Decision Service" section after "Quick start" (a 15–20 line example: propose as agent → accept as agent → confirm as human → supersede → `history`), the permissions table from spec 7.3, the `config.yaml` switch, the journal location, and the power-cut limitation from spec 7.6; change "schema version `1.1`" to `1.2` (1.1 still readable); move "Decision Service Layer" from "Not implemented yet" to "Implemented". Run the README example once as a script against a temp directory to confirm it works.
- [ ] **Step 5: Run** `.venv/Scripts/python -m pytest -q` — expected: all pass, no xfail, no warnings about unknown marks.
- [ ] **Step 6: Commit** — `git add -A && git commit -m "Add service reads and document the Decision Service"`

---

## Spec deviations (deliberate)

- Spec 7.6 says `JSONEdgeRepository` gains `delete(edge_id)`. The unit of work deletes the edge file by path instead (the spec allows it to write files itself), so no repository `delete` is added.
- `InvalidConfig` is added to the error list (Review Focus 2); the spec did not name an error for a bad `config.yaml`.
