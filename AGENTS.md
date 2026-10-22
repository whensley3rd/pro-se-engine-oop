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


# Startup router

`CLAUDE.md` holds the binding session rules (layout, import boundaries) for every client. Read `MASTER_INSTRUCTIONS.md`, `CLAUDE.md`, `PROMPTS.md` and `README.md` before substantive work, and name your session from `PROMPTS.md` (Architect, UI, Feature or Integration) before editing. Run `python tools/validate_boundaries.py` and `python -m pytest` before completing material changes.
