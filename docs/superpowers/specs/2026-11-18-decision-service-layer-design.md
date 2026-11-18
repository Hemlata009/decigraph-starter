# Decision Service Layer — Design

Date: 2026-11-18
Status: Design questions settled with the user (2026-11-18); proceeding to implementation plan
Builds on: DeciGraph Graph Core v0.2.0 (`src/decigraph/`)

## 1. Intent and why

DeciGraph stores engineering decisions (Markdown nodes) and relationships between them
(JSON edges). Today callers talk to the two repositories directly, which lets them write
inconsistent state:

- marking a decision `superseded` and writing its `supersedes` edge are two separate writes;
- cycles are only detected when someone runs `GraphValidator` afterwards;
- nothing records *who* (a person or an AI agent) did *what*, and *when*.

The Decision Service Layer is the single entry point that every future caller uses —
the MCP server, the agent plugin, later GitHub checks. It turns each user-level action
("propose", "accept", "supersede", "link") into one all-or-nothing change that is checked
before it is written, and it records every action in an append-only journal (the "diary").

DeciGraph's audience is software teams using AI coding agents. Two approval modes must
both work (decided by the user):

1. **Suggest, then finalise:** the agent proposes; a human accepts or rejects.
2. **Agent decides alone:** the agent accepts directly. The record must show this was an
   agent decision that no human has confirmed yet, and a human can confirm it later.

## 2. Goals

- One `DecisionService` class exposing all decision and relationship actions.
- Every action is checked against the graph rules **before** any file is written.
- Multi-file actions (e.g. supersede = new decision + edge + old decision status) are
  written together or not at all.
- Every successful action appends one journal event (who, what, when, before/after).
- Both approval modes, controlled by a per-project switch.
- Action names familiar to users of ADR tooling (adr-tools, AdrMcp): propose, accept,
  reject, deprecate, supersede, link, search.
- Return values and errors are typed so the MCP server can wrap them without guessing.

## 3. Non-goals (this step)

- MCP server, agent plugin, CLI.
- MADR/ADR export (planned later; method names are chosen to make it easy).
- LLM-based or semantic search/conflict detection. Search here is plain text + filters.
- GitHub integration.
- Cross-process locking (consistent with the existing README: Git branches are the
  collaboration boundary; an in-process lock is enough).
- Migration of schema 1.0 files.

## 4. Anti-goals (would be a failure even if it works)

- An agent decision that is indistinguishable from a human decision.
- A failed action that leaves some of its files written.
- A journal that becomes a Git merge-conflict hotspot (e.g. one shared log file).
- Pre-existing problems in a repository blocking unrelated new work.
- Breaking existing v0.2.0 APIs or the 32 existing tests.

## 5. Constraints

- Python ≥ 3.10, Pydantic v2, PyYAML; no new runtime dependencies.
- Local-first, Git-friendly: everything is plain files under `.decisions/`.
- Existing decision files are schema `1.1` and must still load.

## 6. Approaches considered

| | Approach | Trade-off | Outcome |
|---|---|---|---|
| 1 | Service class + approval policy + unit of work | Simple; history is only the latest state plus `decided_by`. | Not chosen alone |
| 2 | Approach 1 **plus an append-only journal**, one file per event | Full audit trail of human vs agent actions; slightly more code. One file per event avoids Git conflicts. | **Chosen by the user** |
| — | Switch storage to the adr-tools numbered-file format | Loses typed edges and cycle validation, which are DeciGraph's core. | Rejected |

ADR tools and ADR MCP servers (adr-tools, pyadr, AdrMcp, mcp-adr-analysis-server) are used as
**reference for vocabulary and future export**, not as storage or code dependencies.

## 7. Design

### 7.1 Actors

```python
class ActorKind(str, Enum): HUMAN = "human"; AGENT = "agent"
class Actor(StrictModel):
    kind: ActorKind
    id: str            # e.g. "divyam", "claude-code"
    def label(self) -> str: return f"{self.kind}:{self.id}"   # "agent:claude-code"
```

Every service method takes `actor: Actor` as a required keyword argument.

### 7.2 Schema change: decision schema 1.2

Add one optional field to `Decision`:

```python
class ApprovalMode(str, Enum): HUMAN = "human"; AGENT = "agent"
class Approval(StrictModel):
    mode: ApprovalMode                 # who accepted/rejected
    confirmed_by: str | None = None    # human label who confirmed an agent decision
    confirmed_at: datetime | None = None   # tz-aware
approval: Approval | None = None
```

- `SCHEMA_VERSION` becomes `"1.2"`. Reading accepts `"1.1"` and `"1.2"`; any write by the
  service saves `"1.2"`. A 1.1 file loads with `approval=None`.
- `decided_by` holds the actor label (`human:divyam`, `agent:claude-code`).
- Rule: if `approval.mode == "agent"` then `confirmed_by`/`confirmed_at` are both set or both
  unset; if `mode == "human"` they are unset.
- `GraphValidator` gains a **warning** `unconfirmed_agent_decision` for accepted decisions
  with `approval.mode == "agent"` and no `confirmed_by`. It is a warning, never an error.
- Regenerate `schemas/decision.schema.json`.

### 7.3 Policy (the per-project switch)

File: `.decisions/config.yaml` (optional; committed to Git).

```yaml
allow_agent_accept: true   # default when the file or key is missing
```

Permissions (builder's call to refine wording, not behaviour):

| Action | Human | Agent |
|---|---|---|
| propose, link, unlink, search, get, related | yes | yes |
| accept, supersede | yes | only if `allow_agent_accept` |
| reject, deprecate, confirm | yes | no |

Denied actions raise `PolicyViolation` and write nothing.

### 7.4 Service API

```python
class DecisionService:
    def __init__(self, repository_root, *, directory_name=".decisions",
                 clock: Callable[[], datetime] = utc_now): ...

    # lifecycle
    def propose(self, decision: Decision, *, actor) -> ActionResult
    def accept(self, decision_id, *, actor, expected_revision: int | None = None, note="") -> ActionResult
    def reject(self, decision_id, *, actor, reason: str, expected_revision=None) -> ActionResult
    def deprecate(self, decision_id, *, actor, reason: str, expected_revision=None) -> ActionResult
    def confirm(self, decision_id, *, actor) -> ActionResult   # human signs off an agent acceptance
    def supersede(self, old_id, new: Decision, *, actor, note="") -> ActionResult

    # relationships
    def link(self, source_id, relation, target_id, *, actor, note="") -> ActionResult
    def unlink(self, source_id, relation, target_id, *, actor) -> ActionResult

    # reads (no journal entry)
    def get(self, decision_id) -> Decision
    def search(self, text: str | None = None, query: DecisionQuery | None = None) -> list[Decision]
    def related(self, decision_id, *, relation=None, direction="both") -> list[RelatedDecision]
    def history(self, decision_id) -> list[JournalEvent]
    def validate(self) -> ValidationReport
```

Behaviour notes:

- `propose` always stores `status=proposed`, ignoring any status on the input, and sets
  `proposed_by = actor.label()`.
- `accept` sets `status=accepted`, `decided_by`, `decided_at`, and
  `approval.mode` from the actor kind. `reject` does the same with `rejected`.
- `confirm` only works on accepted decisions with `approval.mode == agent` and no
  confirmation yet; otherwise `InvalidAction`.
- `supersede(old_id, new, actor)` in one unit: create `new` as accepted (approval by
  actor kind), write edge `new supersedes old`, set old to `superseded`. Old must be
  `accepted`. Equivalent to adr-tools `new -s`.
- `link`/`unlink` take `RelationType | str`. Undirected order is normalised by `Edge`.
  `link` on an edge that already exists returns the existing edge without a journal
  entry (idempotent). `unlink` of a missing edge raises `NotFound`.
- `search(text)` is a case-insensitive substring match over title, summary, context and
  rationale, combined with `DecisionQuery` filters. Results are sorted by `updated_at`
  descending (same as the existing `list`).
- `related` returns `RelatedDecision(decision, edge, relation, direction, label)` where
  `label` is the relation name for outgoing and the registry's `reverse_query` for
  incoming (e.g. `depended_on_by`).
- `expected_revision`, when given, must match or `RevisionConflict` is raised.
- Each successful write action returns
  `ActionResult(action, decisions: list[Decision], edges: list[Edge], removed_edges: list[str], event: JournalEvent, warnings: list[ValidationIssue])`.

### 7.5 Checking before writing ("no new errors")

For every write action the service:

1. Loads current decisions and edges, runs `GraphValidator` → `before`.
2. Builds the proposed state in memory (current records with the action's changes applied).
3. Runs `GraphValidator` on the proposed state → `after`.
4. If `after` contains any **error** whose `(code, decision_ids, edge_id)` is not in
   `before`, the action is refused with `GraphRuleViolation(issues=[...])`; nothing is
   written. For cycle errors the issue carries `cycle_path`.
5. New warnings are allowed and are returned in `ActionResult.warnings`.

This keeps pre-existing problems (e.g. from a messy merge) from blocking unrelated work,
while never letting the service add a new one. Status transitions still use the existing
`_is_transition_allowed` table; violating it raises `InvalidAction`.

### 7.6 Unit of work (all-or-nothing writes)

A small `UnitOfWork` collects planned file operations: write decision, write edge,
delete edge, write journal event. On `commit()`:

1. Render every new file to a temp file in its target directory (fsync).
2. For each target that already exists, copy it to a backup temp file.
3. `os.replace` each temp file onto its target; perform deletes last.
4. If any step fails, restore backups, remove newly created files, delete temps,
   then re-raise.
5. On success, delete backups and rebuild `graph.json` once via `GraphBuilder`.

The journal event is written in the same unit of work, so an action and its diary entry
succeed or fail together. A power cut mid-commit can still leave a partial state (true
multi-file atomicity is not available on a plain filesystem); `validate()` will detect it.
This limitation is documented, not solved.

The service holds one in-process `threading.RLock` around steps 7.5 + 7.6.

To support `unlink`, `JSONEdgeRepository` gains `delete(edge_id)`. The unit of work may use
repository-level helpers or write files itself; it must reuse the existing render/serialise
functions so file formats stay identical.

### 7.7 Journal (the diary)

Location: `.decisions/journal/<YYYYMMDDTHHMMSSffffffZ>_<event uuid hex>.json`
— one file per event, committed to Git, never edited after writing. File names sort in
time order; the UUID avoids collisions between branches.

```python
class JournalEvent(StrictModel):
    schema_version: str = "1.0"
    event_id: str                 # "evt_<32 hex>"
    timestamp: datetime           # tz-aware, from the service clock
    actor: Actor
    action: str                   # propose|accept|reject|deprecate|confirm|supersede|link|unlink
    decision_ids: list[str]
    edge_ids: list[str]
    changes: list[RecordChange]   # one per touched record
    note: str = ""                # reason / note passed by the caller
class RecordChange(StrictModel):
    record_id: str
    kind: Literal["decision", "edge"]
    before_revision: int | None   # None = record did not exist
    after_revision: int | None    # None = record deleted
    before_status: str | None
    after_status: str | None
```

The journal stores **what changed**, not full record copies (Git already keeps content
history). `history(decision_id)` reads all journal files and returns the events that mention
that ID, oldest first.

### 7.8 Errors

New module `decigraph/service/errors.py`, all subclasses of `ServiceError`:
`NotFound`, `PolicyViolation`, `InvalidAction`, `GraphRuleViolation(issues)`.
`RevisionConflict` is re-used from `repositories/errors.py`.

### 7.9 Package layout

```
src/decigraph/service/
  __init__.py      # exports DecisionService, Actor, ActorKind, results, errors
  actors.py        # Actor, ActorKind
  policy.py        # DecisionPolicy, load from config.yaml
  journal.py       # JournalEvent, RecordChange, JournalRepository (write/list)
  unit_of_work.py  # UnitOfWork
  results.py       # ActionResult, RelatedDecision
  errors.py
  service.py       # DecisionService
```

`decigraph/__init__.py` re-exports `DecisionService` and `Actor`.

### 7.10 Testing

TDD, pytest, `tmp_path` repositories. At minimum:

- each action's happy path for human and for agent actors;
- policy: agent accept refused when `allow_agent_accept: false`; agent reject/confirm refused;
- `link` that would close a `depends_on` cycle is refused with the cycle path; nothing written;
- `supersede` writes exactly 3 records + 1 journal event; forced failure mid-commit leaves
  the repository byte-identical to before;
- pre-existing dangling edge does not block an unrelated `propose`;
- journal: one event per write action, none for reads, `history()` order;
- 1.1 decision files load and are saved as 1.2 after an update;
- `unconfirmed_agent_decision` warning appears and disappears after `confirm`;
- all 32 existing tests still pass.

## 8. Decided by the user

- Both approval modes (agent suggests / human finalises, and agent decides alone).
- Approach 2: service layer with the journal from day one.
- ADR tools and ADR MCP servers are useful references.

## 9. Claude's calls (correct if wrong)

- Agent-alone decisions are marked `approval.mode=agent` and flagged as an unconfirmed
  warning until a human `confirm`s.
- `allow_agent_accept` defaults to **true**.
- Agents cannot reject, deprecate or confirm.
- "No new errors" rule instead of "repository must be fully valid".
- Journal stores changes, not full snapshots; it is committed, not gitignored.
- Schema bump to 1.2 with read-compatibility for 1.1.

## 10. Left to the builder

- Internal helper structure and naming inside each module.
- Exact exception messages.
- Whether the unit of work calls repository methods or writes files directly
  (format must stay identical).
- Test file organisation.

## 11. Clarifications after builder review (these override earlier sections where they differ)

1. **Schema version test.** `SCHEMA_VERSION` and the `Decision` default become `"1.2"`.
   `tests/test_schema.py::test_decision_schema_v11` is updated to expect `"1.2"` (and gains a
   case proving a `"1.1"` payload still loads). "All existing tests pass" means all others
   pass unchanged. (Claude's call.)
2. **`supersedes` only through `supersede()`.** `link` and `unlink` refuse the `supersedes`
   relation with `InvalidAction`. This keeps the edge and the status change inseparable and
   stops an agent doing half a supersede when `allow_agent_accept` is false. (Claude's call.)
3. **Unreadable files.** Write actions fail fast: if any decision or edge file cannot be
   parsed (e.g. Git conflict markers, schema 1.0), the action raises
   `RepositoryUnreadable(paths=[...])` (a `ServiceError`) naming every bad file, and writes
   nothing. Rules cannot be checked safely against a partly-loaded graph. The anti-goal in
   section 4 is narrowed accordingly: *validator-visible* pre-existing problems must not
   block unrelated work; unreadable files must be fixed first. `get`/`search`/`related`
   behave the same way. (Claude's call.)
4. **Cycles.** In addition to the before/after diff in 7.5, `link` and `supersede` call
   `GraphValidator.would_create_cycle(existing_edges, candidate)` explicitly and refuse with
   `GraphRuleViolation` carrying the cycle path. The existing validator behaviour (one
   reported cycle per relation) is not changed. (Claude's call.)
5. **Typed contracts.**
   - `ActionResult.event` is `JournalEvent | None`. It is `None` only for a no-op
     (`link` on an identical existing edge). The no-op path still runs the policy check.
   - `RecordChange` gains `change: Literal["created", "updated", "deleted"]`. For edges,
     `before_revision`, `after_revision`, `before_status` and `after_status` are always
     `None`; `change` alone says what happened. For decisions, `before_*` is `None` on
     `created`. (Claude's call.)
6. **Agent withdrawing its own work.** Decided by the user: **no**. Only humans may reject,
   deprecate or confirm, including decisions an agent proposed or accepted itself. The
   permission table in 7.3 stands as written.
