---
name: decisions
description: Use in any repository that has a .decisions folder, before designing or changing code and whenever a design choice is made. Looks up the engineering decisions that govern the files you are about to touch, and records new decisions with their reasons, rejected alternatives and the people involved. Also use when asked "why is this code like this", "what did we decide about X", "who approved this", or to check for conflicting decisions before a pull request.
---

# Working with recorded decisions (DeciGraph)

This repository keeps its engineering decisions in `.decisions/`, managed by DeciGraph. Each decision records what was decided, why, which alternatives were rejected, who was involved, and which files it governs. Use the `decigraph` MCP tools; never edit files under `.decisions/` by hand.

## Before you design or edit

1. Call `decisions_for_path` for each file or folder you expect to change. Add `line` to see the decisions behind one specific line.
2. For a topic rather than a file, call `search_decisions` with a few keywords. Try two or three different wordings before concluding nothing exists.
3. Read the full record with `get_decision` when a summary is not enough to tell whether your change fits.

Follow accepted decisions. If the task cannot be done without going against one, stop and tell the user which decision is in the way and why. Do not work around it silently. Decisions marked `superseded`, `deprecated` or `rejected` are history: do not follow them, and do not "fix" code back toward them.

## When a choice is made

Record a decision when the user makes or approves a choice that a future reader would need explained: a technology, a pattern, a constraint, an interface, a trade-off. Do not record trivia (naming one variable, a routine bug fix).

1. Search first so you do not duplicate an existing decision.
2. Call `propose_decision` with:
   - `title`: the decision in a few words ("Use PostgreSQL for orders").
   - `summary`: one or two sentences stating what was decided.
   - `context` and `rationale`: the problem, and why this option won.
   - `alternatives`: each rejected option with `why_not`. This is the part people most often need later.
   - `paths`: the files, folders or globs the decision governs. Be specific; a decision that covers the whole repository is rarely useful.
   - `depends_on`, `conflicts_with`, `related_to`: IDs of existing decisions it relates to.
3. If it replaces an accepted decision, use `supersede_decision` instead, so the old one is kept as history and linked.
4. If it contradicts an accepted decision that is staying, link them with `conflicts_with` and tell the user. The pull-request check will fail until one of them is superseded or deprecated.

## Who decides

You act as an AI agent on behalf of the person whose Git identity is configured. You can propose, link, comment, amend and record implementation. You cannot approve, reject, deprecate or confirm: a person does that in their own terminal.

| Situation | What to do |
|---|---|
| You proposed a decision | Tell the user to run `decigraph accept <id>` (or `reject`) |
| The user said "go ahead, accept it" | Call `accept_decision`. It works only if the project allows agent acceptance; the decision stays flagged until a person runs `decigraph confirm <id>` |
| `accept_decision` is refused | Say so and ask the user to accept it themselves. Do not try another route |
| A human-only command is needed | Give the user the exact command; do not run it yourself |

## After you commit

Add a trailer to the commit message of any commit that carries out a decision, so each line can be traced back to it:

```
Add retry around the payment provider

Decision: dec_3fa9c1d2
```

Use the short ID from the tool result; several `Decision:` lines are fine. If the commit already exists, call `record_implementation` with its hash instead of rewriting history.

## Before a pull request

Call `review_changes` with the base branch. It reports new conflicts between accepted decisions, graph errors such as dependency loops, and the accepted decisions that govern the files you changed. Fix what it reports or tell the user.

## Tools

| Tool | Use it to |
|---|---|
| `decisions_for_path` | See what governs a file or one line |
| `search_decisions` | Find decisions by topic |
| `get_decision` | Read one decision with its links, people and history |
| `decision_overview` | See what is pending, unconfirmed or broken |
| `propose_decision` | Record a new decision |
| `supersede_decision` | Replace an accepted decision |
| `amend_decision` | Fix a proposal. For an accepted decision whose files moved, give the user the command `decigraph amend <id> --path <new path>` |
| `link_decisions` / `unlink_decisions` | Relate two decisions |
| `comment_on_decision` | Add a remark to the history |
| `record_implementation` | Attach commits or pull requests |
| `review_changes` | Preview the pull-request check |

If a tool says the repository does not record decisions yet, ask the user to run `decigraph init`; do not create `.decisions` yourself.

If keyword search finds nothing, say so; do not guess.
