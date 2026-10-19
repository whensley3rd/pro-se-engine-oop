# Case rule library

Human-authored classification rules for this case. The classifier reads these; it never writes here (CLAUDE.md hard rules 6 and 7).

## File naming

One rule per file: `<rule_id>.v<n>.yaml`, e.g. `BOA_DEFENDANT_CHECKING.v1.yaml`.

- `rule_id` is uppercase letters, digits and underscores, unique within the case, never reused.
- Never edit a rule in place. An edit is a new file (`.v2.yaml`) and the manifest or `current_version` field points at it. Prior versions stay.
- Retire a rule by setting `rule_status: retired` (with `retired_at` and `retired_reason`). Do not delete it.
- Only `rule_status: active` rules classify. `draft` rules can be dry-run only.

The `_v1`/`_v2` suffixes are intentional here and only here; the project-root no-suffix convention does not apply inside `rules/` (SCANNER_OPERATING_RULES §11).

## Authoritative references

- Rule schema and load-time validation: `CATALOGING_RULES_DESIGN.md` §5
- Rule lifecycle and dry-run: `SCANNER_OPERATING_RULES.md` §11, §12
- Rules bind to a doc type in `app/doc_types/` and use the eight template variables from Settings.

A new case starts with an empty library. With no active rules, the classifier pauses on the first file.
