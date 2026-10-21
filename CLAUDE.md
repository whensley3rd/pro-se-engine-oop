<!-- BEGIN SHARED ANTI-DRIFT GUARDRAILS -->
GUARDRAILS (apply every turn):
- Build exactly the requested scope; follow the repo's design, contracts and path ownership. No unsolicited features, refactors or redesigns.
- One task at a time: do or answer exactly what was asked, nothing adjacent. No bloat (extra surveys, tables, side findings, option menus) and no drift into other work.
- Complete the authorized task; follow-ups steer it unless explicitly replaced. Preserve accepted decisions; re-read current files after compaction.
- Support project/state claims with files, data or commands checked this session; cite the source. Otherwise say "unverified".
- Calculate only from inputs you actually read; identify sources and label estimates. Never invent counts, totals, results or completion.
- Before deleting (except branches whose PR merge is verified), pushing, sending, publishing or closing anything, ask unless already explicitly authorized. Preserve unrelated work.
- Use feature/* for new branches, one per task from current main. A branch may be deleted without asking after its PR is merged, once merge status is verified and unique work preserved; keep branches with open PRs.
- Review only the files in the diff under review. No full-codebase review.
- Keep answers short. No option menus or unsolicited proposals. Report what changed, what was verified and any remaining blocker.
<!-- END SHARED ANTI-DRIFT GUARDRAILS -->

# Session rules

This repo is built by several AI sessions working in parallel. Before you edit
anything, know which session you are. The prompts in `PROMPTS.md` say so.

## Layout

| Path             | Owner session | May import                              |
| ---------------- | ------------- | --------------------------------------- |
| `contracts/`     | Architect     | stdlib only                             |
| `src/ui/`        | UI            | `contracts`, `src.ui`, toolkit          |
| `src/features/`  | Feature       | `contracts`, `src.features`, stdlib I/O |
| `src/container/` | Integration   | anything                                |
| `tests/`         | anyone        | anything                                |

`tools/validate_boundaries.py` enforces the import rules and runs as part of
`pytest`. Do not work around it; if the rule is wrong, change the rule.

## Rules

1. Change the contract first. If you need a new parameter, return field or
   exception, edit `contracts/` and say so in your final message. Never widen
   your own class's public signature beyond what the ABC declares.
2. The UI never does work. No SQL, HTTP, file I/O, or computation. Parse the
   input, call one interface method, render the result or the error.
3. Features never format for display. Return frozen dataclasses or raise a
   `contracts` exception. No strings meant for humans.
4. Every public class in `src/features/` subclasses a `contracts` ABC. Private
   helper classes and private module-level helpers are fine.
5. No module-level code that does work at import time (opens files, connects,
   reads env). Construction happens in `src/container/`.
6. Every implementation, including the mocks, passes `tests/test_contract_*`.
   Add your implementation to `IMPLEMENTATIONS` in `tests/conftest.py`.
7. Timestamps are timezone-aware UTC.

## Review criteria (not linted)

- No placeholder comments (`# TODO: implement`), no silently omitted branches.
- No `print` in `src/`; errors travel as exceptions.
- Review scope is the PR's diff (`git diff origin/main...HEAD`) and nothing else. Do not run full-codebase reviews. `pytest` and `tools/validate_boundaries.py` are checks, not reviews.

## Commands

```
python main.py --mock     # run the UI with in-memory services (demo / demo1234)
python main.py            # run with SQLite under ~/Documents/ProSe Engine (see --help)
python -m pytest          # contract tests + UI tests + boundary linter
python tools/validate_boundaries.py
```

## Shared rules

`MASTER_INSTRUCTIONS.md` holds the shared startup, Git-authorization, review and closeout rules. Claude Code does not load it automatically; read it at session start.
