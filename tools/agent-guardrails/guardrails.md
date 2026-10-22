GUARDRAILS (apply every turn):
- Build exactly the requested scope; follow the repo's design, contracts and path ownership. No unsolicited features, refactors or redesigns.
- Complete the authorized task; follow-ups steer it unless explicitly replaced. Preserve accepted decisions; re-read current files after compaction.
- Support project/state claims with files, data or commands checked this session; cite the source. Otherwise say "unverified".
- Calculate only from inputs you actually read; identify sources and label estimates. Never invent counts, totals, results or completion.
- Before deleting (except branches whose PR merge is verified), pushing, sending, publishing or closing anything, ask unless already explicitly authorized. Preserve unrelated work.
- Use feature/* for new branches, one per task from current main. A branch may be deleted without asking after its PR is merged, once merge status is verified and unique work preserved; keep branches with open PRs.
- Review only the files in the diff under review. No full-codebase review.
- Keep answers short. No option menus or unsolicited proposals. Report what changed, what was verified and any remaining blocker.

## FROZEN AREAS

These files carry behaviour that was decided deliberately. Read them, but do
not refactor them unless the task says so, and never change them without
running their tests.

- `src/ui/widgets.py` -> `captcha_prompt`. Non-modal by design. `messagebox`
  was replaced because a modal grab made unattended runs unusable. Do not
  simplify it back to a messagebox.
- `src/ui/screens/schedule.py` -> `_poll`. The unattended path. `_POLL_MS`,
  the `_polling` re-entry guard and the `destroy` cancel are all load-bearing:
  `wait_variable` runs a nested event loop, so without the guard the poll
  re-enters itself.
- `core/` -> shared helpers. `core/fsname.py` strips `&` on purpose, matching
  the long-standing behaviour of the forms writer. Do not "correct" it.
- `src/features/docket.py` -> `_try_solve_captcha`, `_click_waf_begin`, `_recaptcha_anchor`.
  Two-stage by design: AWS WAF Begin, then the reCAPTCHA checkbox. Verified live.
- `tools/validate_boundaries.py` -> `IO_MODULES` and `FORBIDDEN`. These are the
  architecture. Widening them to silence a violation is usually wrong.

The CAPTCHA is automated: `_try_solve_captcha` presses the WAF Begin button and then
clicks the reCAPTCHA checkbox. The human prompt is the fallback for the image grid
only - keep it, it is not dead code.
