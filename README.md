# DeciGraph Graph Core v0.2.0

A Git-friendly, local-first foundation for storing engineering decisions and the relationships between them.

## Architecture

```text
your-project/
└── .decisions/
    ├── decisions/                 # canonical decision nodes (Markdown + YAML frontmatter)
    │   ├── dec_<32-hex-id>.md
    │   └── ...
    └── graph/
        ├── edges/                  # canonical relationship edges (one JSON file per edge)
        │   ├── edge_<32-hex-id>.json
        │   └── ...
        └── index/
            └── graph.json          # generated cache; ignored by Git
```

**Sources of truth:** decision Markdown files and edge JSON files. `graph.json` is generated from them, is safe to delete, and should be rebuilt after checkout, branch changes, merges, or repository mutations. This avoids a single generated graph file becoming a merge-conflict hotspot.

## Relationship semantics

The central registry in `src/decigraph/graph/relationships.py` defines each relation's directionality, reverse-query label, and cycle policy.

| Stored relation | Directionality | Cycles | Reverse query label |
|---|---|---|---|
| `depends_on` | Directed | Rejected | `depended_on_by` |
| `supersedes` | Directed | Rejected | `superseded_by` |
| `conflicts_with` | Undirected | Allowed | `conflicts_with` |
| `related_to` | Undirected | Allowed | `related_to` |

A relationship is stored once. For undirected relationships, endpoints are normalized before generating the deterministic edge ID, so `A conflicts_with B` and `B conflicts_with A` resolve to the same edge. For directed relationships, source and target order is preserved.

`incoming` and `outgoing` adjacency arrays both point to the same edge ID. For undirected relations, the edge is visible from both endpoints in both indexes. Reverse-query labels are metadata for retrieval and do not create a second stored edge.

## Install

Python 3.10 or newer is required.

```bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

## Quick start

```python
from pathlib import Path
from decigraph import Decision, Edge, GraphBuilder, JSONEdgeRepository, MarkdownDecisionRepository, RelationType

root = Path.cwd()
decisions = MarkdownDecisionRepository(root)
edges = JSONEdgeRepository(root)

payment = decisions.create(Decision(
    title="Implement payment processing",
    summary="Payment processing uses the platform authentication service.",
    scope={"components": ["payments"]},
))
auth = decisions.create(Decision(
    title="Implement authentication",
    summary="Provide authenticated identity and service tokens.",
    scope={"components": ["identity"]},
))

edge = Edge.create(payment.id, RelationType.DEPENDS_ON, auth.id)
edges.create(edge)

graph = GraphBuilder(root, decisions, edges).build()
print("Payment dependencies:", graph.adjacency.outgoing[payment.id])
print("Decisions depending on auth:", graph.adjacency.incoming[auth.id])
```

## Decision Service

`DecisionService` is the single entry point for callers (the future MCP server, agent plugin and CI checks). Use it instead of the repositories. Every action is checked against the graph rules **before** anything is written, multi-file actions are written together or not at all, and every action is recorded in a journal.

```python
from pathlib import Path
from decigraph import Actor, Decision, DecisionService

service = DecisionService(Path.cwd())
agent, human = Actor.agent("claude-code"), Actor.human("divyam")

# The agent proposes and (if the project allows it) accepts on its own.
mysql = service.propose(Decision(title="Use MySQL", summary="Primary relational store."), actor=agent).decisions[0]
result = service.accept(mysql.id, actor=agent)
print([w.code for w in result.warnings])   # ['unconfirmed_agent_decision']

# A human signs off the agent's decision.
service.confirm(mysql.id, actor=human)

# Replace it: new decision + supersedes edge + old status change, as one action.
new, old = service.supersede(
    mysql.id, Decision(title="Use PostgreSQL", summary="Better fit for our workload."),
    actor=human, note="scaling limits",
).decisions
print(old.status)                           # superseded

print([e.action for e in service.history(mysql.id)])   # ['propose', 'accept', 'confirm', 'supersede']
print([r.label for r in service.related(mysql.id)])    # ['superseded_by']
```

### Actions

| Action | What it does | Human | Agent |
|---|---|---|---|
| `propose` | Save a new decision as `proposed` | yes | yes |
| `accept` | `proposed` -> `accepted` | yes | only if `allow_agent_accept` |
| `supersede` | Replace an accepted decision with a new one | yes | only if `allow_agent_accept` |
| `reject` | `proposed` -> `rejected` (reason required) | yes | no |
| `deprecate` | Retire a decision (reason required) | yes | no |
| `confirm` | Sign off a decision an agent accepted | yes | no |
| `link` / `unlink` | Add or remove `depends_on`, `conflicts_with`, `related_to` | yes | yes |
| `get`, `search`, `related`, `history`, `validate` | Read-only | yes | yes |

`supersedes` relationships are created only by `supersede()`, so the edge and the old decision's status can never go out of step.

### Two approval modes

- **Agent suggests, human finalises:** the agent calls `propose`; a human calls `accept` or `reject`.
- **Agent decides alone:** the agent calls `accept`. The record is stored with `approval.mode: agent`, and `validate()` reports the warning `unconfirmed_agent_decision` until a human calls `confirm`.

To forbid agents from accepting on their own, commit `.decisions/config.yaml`:

```yaml
allow_agent_accept: false   # default is true
```

### Errors

Service errors subclass `ServiceError`: `NotFound`, `PolicyViolation`, `InvalidAction`, `InvalidConfig`, `GraphRuleViolation` (carries `.issues`, including the cycle path) and `RepositoryUnreadable` (carries `.paths`). Two errors are shared with the repositories and subclass `RepositoryError` instead: `DecisionAlreadyExists` and `RevisionConflict`. A refused action writes nothing.

Problems that already exist in a repository (for example a dangling edge after a merge) do not block unrelated actions; only *new* errors are refused. Files that cannot be parsed at all (such as Git conflict markers) must be fixed first: every action raises `RepositoryUnreadable` naming them.

### Journal

Each successful write action adds one file under `.decisions/journal/<UTC timestamp>_<event id>.json` recording who did what, when, and the before/after revision and status. One file per event keeps the journal free of merge conflicts; commit these files. `service.history(decision_id)` returns a decision's events, oldest first.

### Known limitation

If a write fails part-way, every changed file is put back and the error is re-raised. Two limits remain, because a plain filesystem has no multi-file transaction: a file that cannot be put back (for example one locked by another program) is listed in the error's `unrestored` attribute, and a power cut in the middle of a write can leave a partial state. `service.validate()` catches many such states (for example a `superseded` decision without its edge) but not all of them.

`graph.json` is a generated cache. If it cannot be rebuilt after an action, the action still succeeds and the result carries the warning `index_rebuild_failed`.

## Validation

```python
from decigraph import GraphBuilder, GraphValidator, MergeAnalyzer

builder = GraphBuilder(root, decisions, edges)
all_decisions, all_edges = builder.load_source_records()
report = GraphValidator().validate(all_decisions, all_edges)

if not report.is_valid:
    for issue in report.errors:
        print(issue.code, issue.message, issue.cycle_path)

merge_review = MergeAnalyzer().analyze(all_decisions, all_edges)
for finding in merge_review.findings:
    print(finding.severity, finding.code, finding.message)
```

### What is checked

- Every edge endpoint must refer to an existing decision.
- Self-links, malformed IDs, noncanonical undirected edges and duplicate relationships are rejected.
- A decision marked `superseded` must have an incoming `supersedes` edge.
- The `depends_on` and `supersedes` graphs are checked independently for directed cycles.
- Cycles in `conflicts_with` and `related_to` are valid and are not treated as deadlocks.
- Merge analysis flags explicit conflicts between accepted decisions and overlapping accepted scopes for human review. Scope overlap is a signal, not proof of contradiction.
- Natural-language contradiction detection is not implemented in this deterministic core.

`GraphValidator.would_create_cycle(existing_edges, candidate)` checks whether a proposed `depends_on` or `supersedes` edge would close a cycle and returns the cycle path when it would.

## Git branch workflow

1. Developers work on separate branches; each decision and each edge is its own file.
2. Validate the branch graph for early feedback.
3. Merge branches using Git.
4. Rebuild the generated graph from the merged decision and edge files.
5. Run structural, cycle and semantic-review checks on the merged graph.

Two branches can each be locally valid and still create a cycle when their edge sets are combined. The post-merge validation catches this. DeciGraph reports the cycle and does not silently rewrite or delete decisions.

Cross-process locking is intentionally deferred in this prototype: Git branches are the collaboration boundary. Individual writes use temporary files and atomic replacement to avoid partially-written records.

## Schema evolution

Decision records use schema version `1.2`, which adds the optional `approval` field. Version `1.1` files are still read and are saved as `1.2` on their next change. Embedded `relationships[]` has been removed. Old `1.0` decision files need an explicit migration that extracts their relationships into edge files before they are opened by this version. This starter does not automatically migrate old records.

JSON Schemas are included in `schemas/` and generated from the Pydantic v2 models.

## Current scope and next work

Implemented: decision and edge schemas, Markdown and JSON repositories, deterministic edge IDs, relationship registry, generated graph index, adjacency indexes, structural validation, per-relation cycle validation, candidate-edge cycle checks, merge-review findings, and the Decision Service Layer (checked all-or-nothing actions, human/agent approval policy, journal).

Not implemented yet: v1.0 migration utility, MCP tools, coding-agent Skill, GitHub PR/check integration, merge-base diff analysis, and LLM-based semantic contradiction detection.
