# Inbox

Routed proposals awaiting triage. See `~/projects/claude-code-config/docs/routing.md`.

(empty)

## A one-time `local/` cleanup pass, once per machine (claude-code-config, 2026-12-15)

**Trigger:** Thomas finds `local/` folders piling up across projects, which makes his own files hard to find. Since 2026-12-15 an item in `local/` stays only with a lasting reason (a script a later session reruns, input data, a machine-specific file, a file of his), and `/wrapup` deletes what a session made once its outcome is in tracked docs (global CLAUDE.md, the `local/` bullet; `/wrapup` step 3c). That stops new clutter but leaves the backlog: here, on minis, 33 top-level entries (663M), 14 of them Codex folders in the layout used before 2026-12-01, out of Codex's reach since. Timmy's copy differs.

**Proposal:** one pass with Thomas on each machine, when convenient. `~/projects/claude-code-config/tools/local-audit.py erga` lists every entry oldest first with its size, last change and the tracked files citing it, and changes nothing. Propose by group; he decides each. Approved items move with `mv -n` into `local/_to-delete-<date>/`, plus a todo line to delete that folder 14 days on (the script flags it once due). A "-" under "cited by" is a lead, not a verdict: a dated family can be cited by pattern, and a script can build a path no grep finds. Codex task folders under `local/codex/` follow the `/codex` skill's After the run, step 6; agy folders stay until its trial verdict. Worked example: the hub's own pass on minis, 123 entries down to 47.
