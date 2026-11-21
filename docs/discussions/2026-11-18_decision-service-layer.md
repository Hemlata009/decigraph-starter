# Discussion: building the Decision Service Layer

Dates: 2026-11-18 to 2026-11-22
Related files: [design](../superpowers/specs/2026-11-18-decision-service-layer-design.md), [build plan](../superpowers/plans/2026-11-18-decision-service-layer.md)

## The question

What should we build after the Graph Core, and how should it work?

## Plain-language summary

1. **What we built:** one "front desk" that every caller must go through to suggest, approve, reject, retire, confirm, replace, link, unlink and search decisions.
2. **Why:** before this, callers touched the files directly. Two things that must change together (for example "mark the old decision replaced" and "add the replaces link") could go out of step, and loops were only found afterwards.
3. **How it behaves:**
   - It checks first and saves second. A request that would create a new mistake is refused and nothing is saved.
   - It saves all the files of one action, or none of them.
   - It writes one small diary file for every action: who, what, when.
4. **Analogy:** a control panel with interlocks in front of the wiring. Each button checks that it is safe, does the whole job or none of it, and logs who pressed it.
5. **Tiny example:** "Payments needs Login" is saved. Later someone asks for "Login needs Payments". The front desk refuses and shows the loop: Payments -> Login -> Payments.

## Options considered and what was chosen

| # | Question | Options | Decision | Reason |
|---|---|---|---|---|
| 1 | Who may approve a decision? | (A) AI suggests, a person approves. (B) AI approves alone. | **Both.** An AI approval is flagged "not yet checked by a person" until a person confirms it. A project switch can turn AI approval off. | The team wants speed and an honest record of who said yes. |
| 2 | How to build it? | (1) Front desk + rule book. (2) Same, plus a diary from day one. (3) Switch storage to the adr-tools file format. | **Option 2.** | With AI able to decide alone, a full history matters from the start. Option 3 would lose the links and loop checks. |
| 3 | Use existing open-source tools? | adr-tools, pyadr, AdrMcp, mcp-adr-analysis-server, Basic Memory | **Use as reference only** (action names, later export). Keep our own file format. | None of them has typed links, loop checks and approval together. |
| 4 | May the AI take back its own suggestion? | (A) Yes, only its own unconfirmed ones. (B) No, only people reject or retire. | **B.** | Keeps the rule simple and strict. |
| 5 | How to run the build? | (1) One session builds, one reviewer at the end. (2) A fresh helper and reviewer per step. | **Option 1.** | Cheaper and faster; the steps depend on each other. |

## Result

- 8 build steps, each with its checks written first.
- 108 automatic checks pass (32 before this work).
- An independent reviewer found one serious problem (a locked file could leave a half-done "replace") and three smaller ones. All four were fixed, each with a check that failed first.

## Known small gaps (not fixed, by choice)

1. Asking "what is connected" with a made-up link type gives a generic error.
2. The allowed status moves are written in two places.
3. Two front desks opened on the same folder in one program do not block each other.
4. Linking the same pair twice with a new note keeps the old note.

## Next steps

1. Merge the branch `feature/decision-service-layer` into `main` (owner's decision).
2. Build the MCP server on top of the service.
3. Then the agent plugin, finding relevant decisions, spotting disagreements, and GitHub checks.

## Technical explanation

- New package `src/decigraph/service/`: `DecisionService`, `Actor`, `DecisionPolicy`, `JournalEvent`, `UnitOfWork`, typed errors (`NotFound`, `PolicyViolation`, `InvalidAction`, `InvalidConfig`, `GraphRuleViolation`, `RepositoryUnreadable`).
- Decision schema 1.1 -> 1.2: optional `approval {mode, confirmed_by, confirmed_at}`; 1.1 files are upgraded on read. New validator warning `unconfirmed_agent_decision`.
- Every write goes through `_apply`: run `GraphValidator` on the current and the proposed in-memory state, refuse any error not already present, build one journal event, commit all files through `UnitOfWork` (temp files, backups, `os.replace`, per-file best-effort rollback), then rebuild `graph.json` (a rebuild failure is a warning, not an error).
- `link` and `supersede` also call `GraphValidator.would_create_cycle`, because the validator reports only one cycle per relation.
- `supersedes` edges are created only by `supersede()`; `link`/`unlink` refuse that relation.
- Policy file: `.decisions/config.yaml`, key `allow_agent_accept` (default `true`).
- Journal: `.decisions/journal/<UTC timestamp>_<event id>.json`, one file per event, committed to Git.
- Limits: no cross-process locking; a power cut mid-write can leave a partial state; a file locked by another program is reported in the error's `unrestored` attribute.
