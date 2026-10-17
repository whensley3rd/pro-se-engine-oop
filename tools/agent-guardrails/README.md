# Agent guardrails

`guardrails.md` holds the shared anti-drift rules. On every submitted prompt,
the `UserPromptSubmit` hooks run `emit_guardrails.py`, which prints that file
into the session. The hook doesn't read or log the prompt.

- Claude Code: `.claude/settings.json` runs
  `python -B "$CLAUDE_PROJECT_DIR/tools/agent-guardrails/emit_guardrails.py"`.
- Codex: `.codex/hooks.json` runs `python -B tools/agent-guardrails/emit_guardrails.py`
  from the repository root. Review and trust the hook in Codex's `/hooks`;
  Codex skips untrusted hooks.

The same rules appear as a marked block at the top of `CLAUDE.md` and
`AGENTS.md`. When you edit `guardrails.md`, update those two blocks to match.

Copied from `../.agent-guardrails` on 2026-10-17 so this repo no longer depends
on a folder outside it. Other projects' hooks may still point at that folder.
