# DeciGraph for VS Code

See the decisions behind the code you are reading, and approve decisions without leaving the editor.

| Feature | Where |
|---|---|
| The decision behind the current line, shown at the end of the line | Editor |
| Hover a marked line for the decision, who made it and when | Editor |
| "N decisions govern this file" | Top of each file |
| Decisions grouped by what needs you first, with Accept / Reject / Confirm buttons | Decisions view in the activity bar |
| The decision graph, with people and history | Command: **DeciGraph: Show Decision Graph** |
| Every change to every decision, newest first, with one coloured rail per decision (like a commit graph) | Command: **DeciGraph: Show Decision History**, or the History tab of the graph |
| Propose a decision for the current file | Command: **DeciGraph: Propose a Decision…** |

## Requirements

The `decigraph` command line must be installed (see the [main README](https://github.com/Hemlata009/decigraph-starter#install)). If it is not on your PATH, set **DeciGraph: Command** in Settings to the full command, for example `/path/to/venv/bin/decigraph`.

Line-level annotations come from Git history: a line shows a decision when the commit that last changed it names one in a `Decision:` trailer. Unsaved files show file-level decisions only.

Actions you take here are recorded under your Git identity (`git config user.email`).
