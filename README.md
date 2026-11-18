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

Decision records use schema version `1.1`; embedded `relationships[]` has been removed. Old `1.0` decision files need an explicit migration that extracts their relationships into edge files before they are opened by this version. This starter does not automatically migrate old records.

JSON Schemas are included in `schemas/` and generated from the Pydantic v2 models.

## Current scope and next work

Implemented: decision and edge schemas, Markdown and JSON repositories, deterministic edge IDs, relationship registry, generated graph index, adjacency indexes, structural validation, per-relation cycle validation, candidate-edge cycle checks, and merge-review findings.

Not implemented yet: v1.0 migration utility, Decision Service Layer, MCP tools, coding-agent Skill, GitHub PR/check integration, merge-base diff analysis, and LLM-based semantic contradiction detection.
