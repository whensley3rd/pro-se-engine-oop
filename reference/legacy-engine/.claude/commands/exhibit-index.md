# /exhibit-index — Maintain the exhibit list

The filed motion + AOC-G-150 evidence log control. Working drafts are subject to change. Exhibit letters are NOT locked until filed.

## Sub-commands

### `view`
Read the current exhibit index in `cases/<case>/exhibits/` (highest version number is current).
Output: clean table with Letter | Document | Source filename | Used in (phase / motion) | Filed status (admitted / pending / withdrawn).

### `propose <letter> <document>`
Adding a new exhibit:
1. Verify letter not already used in current scheme.
2. Verify the source document exists in the case folder.
3. Confirm content description matches what's in the document (don't trust the filename).
4. Write a proposed update; show before/after. Wait for approval.
5. After approval, update the exhibit index file (new version) and write a ledger row.

### `audit`
1. **Letter collisions** — any letter assigned twice?
2. **Filed-vs-served drift** — does the current scheme match the AOC-G-150 / filed motion? If not, flag (LESSONS_LEARNED L1 + L10).
3. **Phase budget** — Phase 1 ≤3 named, Phase 2 ≤5, Phase 3 ≤6 (or per case `CLAUDE.md`).
4. **Dual-record exhibits** — any exhibit also in evidence from a prior hearing? If yes, ensure dual-record podium language is in the relevant scripts.
5. **Source files exist** — every letter must point to a file actually in `exhibits/` or referenced from another folder.

### `freeze`
After AOC-G-150 / Notice of Supplemental Exhibits is filed:
1. Mark the version `LOCKED` in the filename.
2. Update case `CLAUDE.md` to reference the locked version.
3. Generate a one-page podium reference (letter | one-line description) for hearing folder.

## Hard rules

- **Exhibit letters live in the filed scheme, not in the skill or in CLAUDE.md.** (LESSONS_LEARNED L1.)
- **At the podium, always pair letter with description** — OC may hold an old list. (LESSONS_LEARNED L10.)
- **Check prior-hearing record** before designating an exhibit as "supplemental." (LESSONS_LEARNED L11.)
- **Never auto-renumber.** Operator approves any letter reassignment, then cascade updates everywhere it lands.
