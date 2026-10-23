# Cases

Each subfolder here is one case. Naming convention: court file number with no spaces or hyphens (e.g., `25CVD001234`, not `25-CVD-1234`).

To start a new case:

```bash
cp -r cases/_TEMPLATE cases/<YOUR_CASE_NO>
```

Then run `/case-init` in Claude Code to populate `CLAUDE.md`, `LESSONS_LEARNED.md`, `ledger.xlsx`, and `exhibit-index.docx` from the templates.

`_TEMPLATE/` is a skeleton — do not edit it directly. Edits to `_TEMPLATE` propagate to every new case scaffolded from it, so be intentional.
