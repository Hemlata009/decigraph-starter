# Discussion: building the full platform

Date: 2026-11-22

## The question

What should DeciGraph become so that developers actually use it, and how do we get there from the service layer?

## What developers complain about (community research)

Sources were blog posts, forum threads, issue trackers and a few papers; most are opinion, not measurement.

| Pain point | Where it shows up | What we built for it |
|---|---|---|
| AI agents forget decisions between sessions and re-explain costs time | SD Times, Indie Hackers, Product Hunt threads | Session-start hook lists accepted decisions; MCP tools to look them up |
| Agents read rule files but do not reliably follow them | Claude Code issues, DEV posts | Pre-edit hook puts the governing decisions in front of the agent at the moment it edits; a CI check as the backstop |
| Stale records mislead people and agents | Blog posts on ADR practice | Statuses, supersede, a review date, and warnings for paths that no longer exist |
| Agent-written memory turns a guess into a "fact" | Cursor forum, DEV posts | Agent decisions are flagged until a person confirms; agents cannot approve |
| Nobody knows who decided, or who approved | RFC and decision-log write-ups | Git identity on every action, multi-person sign-off, a journal, a "who" view |
| "Why is this line like this?" is lost after the commit | Research on commit rationale | `decigraph why file:line`, editor annotations, commit trailers |
| Decisions are hard to find when you need them | ADR tooling discussions | Lookup by file path, ranked search, a graph view |
| Conflicting decisions across teams are found late | ADR compliance tools | A pull-request check that reports conflicts and cycles after merge |
| Writing records is overhead | ADR anti-pattern lists | The agent drafts the record; a person only approves |

## Decisions

See the rows dated 2026-11-22 in the [decision log](../decisions.md). The owner approved the first five and delegated the rest.

## Reasons for Claude's calls

| Decision | Reason | Rejected alternative |
|---|---|---|
| Python 3.11 minimum | 3.10 is end-of-life and FastMCP 4.2 requires 3.11 | Pin FastMCP below 4.2 to keep 3.10 |
| Git e-mail as identity | Every developer already has one; no accounts to manage | A users file, or GitHub logins (needs network) |
| Agent shell acts as the agent | Stops an agent approving its own work by calling the command line | Trusting whoever runs the command |
| Quorum in `config.yaml` | The rule is versioned and reviewed like code | Per-decision reviewer lists |
| Accepted text is fixed | People signed that text; changing it would falsify the record | Free editing with a history |
| Lock file | The editor, the agent and the terminal now write at the same time | Keep relying on Git branches alone |
| No human-only MCP tools | The agent should not be able to decide for people | A confirmation prompt inside the tool |
| Fail only on new problems | A messy base branch must not block unrelated work | Fail on any problem |

## Known limits

- The line between "person" and "agent" on one machine is advisory: an agent could unset the environment variable that marks its shell. The pull-request check and code review are the real gate.
- Finding contradictions is manual or agent-assisted: someone has to link two decisions as conflicting. Overlapping scope is reported only as a hint.
