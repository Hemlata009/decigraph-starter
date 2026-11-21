# Discussion: project setup and progress check

Date: 2026-11-18

## Questions asked

1. Put the project under version tracking and on GitHub.
2. What does the project do?
3. On a scale of 1 to 10, how far along is the app?

## Plain-language summary

1. **Tracking:** the folder now keeps a logbook of every change, and a private copy lives on GitHub.
2. **What the project does:** it writes each team choice as its own small file, links choices together ("needs", "replaces", "clashes with", "is related to"), draws one combined map, and catches mistakes such as loops.
3. **Progress score: about 2 out of 10** against the full plan. The base that exists is good (about 8 out of 10), but it is one part out of seven.
4. **Analogy:** a car with a strong chassis and wiring, but no engine, steering or dashboard yet.

## Decisions

| Decision | Reason |
|---|---|
| GitHub repository is **private** | Safe default; can be made public later. |
| Generated folders (`.venv`, `*.egg-info`, `graph.json`) and `.env` are not tracked | They are built by the computer or hold secrets. |
| Next piece to build: the **Decision Service Layer** | The MCP server and the plugin both sit on it. |

## Score by part (at the time of the discussion)

| Part | Weight | Done |
|---|---|---|
| Decision store and graph core | 20% | ~90% |
| Decision service layer | 10% | 0% (now built, see the service layer discussion) |
| MCP server | 15% | 0% |
| Agent plugin | 10% | 0% |
| Finding relevant decisions and spotting disagreements | 20% | 0% |
| GitHub integration | 15% | 0% |
| Production readiness | 10% | ~15% |

## Next steps

1. Build the Decision Service Layer (done on branch `feature/decision-service-layer`).
2. Then the MCP server.

## Technical explanation

- Repository: `https://github.com/Hemlata009/decigraph-starter` (private), default branch `main`.
- Stack: Python 3.10+, Pydantic v2, PyYAML, pytest. Library only; no CLI or server yet.
- Rough edges noted in the v0.2.0 core: edge errors reuse decision exception classes; an unreachable self-loop branch in `would_create_cycle`; repeated `hasattr(status, "value")`; status change and `supersedes` edge were separate writes (solved by the service layer).
