---
name: decide
description: Record the decision that was just made in this conversation as a DeciGraph proposal. Use when the user says "record this decision", "log that", "/decide", or after the user settles a design question.
---

# Record the decision just made

1. Work out, from the conversation, the one decision to record. If two separate choices were made, record two decisions. If it is unclear what was decided, ask the user one short question.
2. Call `search_decisions` with the main keywords. If an accepted decision already says the same thing, tell the user and stop. If one says the opposite, plan to supersede it or link it as a conflict (step 4).
3. Draft the record from what was actually said. Do not invent reasons or alternatives that were not discussed; leave a field empty instead.
4. Call `propose_decision` (or `supersede_decision` when it replaces an accepted decision). Include every alternative that was considered with why it lost, and the paths the decision governs.
5. Tell the user in two or three lines: the title, the short ID, and the command for them to accept it (`decigraph accept <id>`), or that you accepted it if they told you to and the project allows it.
