# Decision log

From 2026-11-22 this project records its decisions in `.decisions/` with DeciGraph itself (`decigraph list`, `decigraph graph`). This table is kept as the history up to that point.

One line per decision. Newest at the bottom.

| Date | Decision | Discussion |
|---|---|---|
| 2026-11-18 | Track the project with Git; keep a **private** copy on GitHub. | [project setup](discussions/2026-11-18_project-setup-and-progress.md) |
| 2026-11-18 | Do not track generated folders or `.env`. | [project setup](discussions/2026-11-18_project-setup-and-progress.md) |
| 2026-11-18 | Build the Decision Service Layer next. | [project setup](discussions/2026-11-18_project-setup-and-progress.md) |
| 2026-11-18 | Support both approval modes: AI suggests and a person approves, or AI approves alone (flagged until a person confirms). | [service layer](discussions/2026-11-18_decision-service-layer.md) |
| 2026-11-18 | Build the service layer with a diary (journal) from day one. | [service layer](discussions/2026-11-18_decision-service-layer.md) |
| 2026-11-18 | Use ADR tools and ADR MCP servers as reference only; keep our own file format. | [service layer](discussions/2026-11-18_decision-service-layer.md) |
| 2026-11-18 | Only people may reject, retire or confirm decisions; the AI cannot withdraw its own. | [service layer](discussions/2026-11-18_decision-service-layer.md) |
| 2026-11-19 | Build in one session with one independent review at the end. | [service layer](discussions/2026-11-18_decision-service-layer.md) |
| 2026-11-22 | Push the service layer branch to GitHub. | [service layer](discussions/2026-11-18_decision-service-layer.md) |
| 2026-11-22 | Build the MCP server on FastMCP, shipped as an optional extra (`decigraph-core[mcp]`) so the core keeps two dependencies. Owner approved Claude's recommendation. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | MADR is an export format only; our own file format stays the source of truth. Owner approved. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | No semantic (embedding) search for now: ranked keyword search plus "which decisions cover this file". Revisit only if real misses are measured. Owner approved. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Line-level tracing uses `git blame` plus a `Decision:` commit trailer (and `implementation.commits`). Owner approved. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Reach developers through a Claude Code plugin (skill + MCP + hooks), a VS Code extension, and a GitHub check; a command line is added because the check and the editor both need it. Owner approved. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Owner delegated every remaining build decision to Claude for this build: multi-user support, plugin, editor extension, GitHub integration and demo repositories, no questions asked. Rows below marked "Claude's call" were made under that mandate. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: minimum Python is 3.11 (3.10 reached end of life; FastMCP 4.2 needs 3.11). | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: a person is identified by their Git e-mail. A command run inside an agent's shell acts as that agent "on behalf of" the Git user, so human-only actions stay with people. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: multi-person sign-off. `required_approvals`, an optional `approvers` list and `allow_self_approval` in `config.yaml`; an agent can never bypass a quorum. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: the text of an accepted decision cannot be edited (only its scope and review date); editing a proposal drops approvals already given. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: one writer at a time across processes, using a lock file (replaces the earlier "no cross-process locking" limit). | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: the MCP server offers no approve, reject, deprecate or confirm tool. People decide through the command line or the editor. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: the pull-request check fails on new graph errors and new conflicts between accepted decisions; problems already on the base branch are shown but do not fail. | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: search ranks by matched words and field importance instead of newest-first (changes the order asserted by one earlier test). | [platform build](discussions/2026-11-22_platform-build.md) |
| 2026-11-22 | Claude's call: decision schema 1.3 adds `approvals` and `review_by`; 1.1 and 1.2 files still load. | [platform build](discussions/2026-11-22_platform-build.md) |
