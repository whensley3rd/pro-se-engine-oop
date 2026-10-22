# Legacy PDF corpus backfill

The backfill command is dry-run by default. It accepts an operator-supplied
source path; it does not assume a drive letter or import legacy classifications,
learned patterns, or click-anchor sets. The original corpus remains read-only.
Intake records physical files only. Run classification against current active
rules separately, then resolve each proposal through the human review workflow.

## Preview the first batch

```sh
python -m scripts.legacy_corpus_backfill --source-root "<confirmed 730-file PDF tree>"
```

The preview checks that the tree contains exactly 730 regular PDF files,
recognizes PDF headers, and contains no other regular files. It opens no
database. For a later batch, provide its expected count explicitly; the
4,284-file tree is a separate batch and is not the default.

## Apply intake

First confirm the source path and target workspace. Close the application so
that the database snapshot is stable, then run:

```sh
python -m scripts.legacy_corpus_backfill \
  --source-root "<confirmed 730-file PDF tree>" \
  --apply \
  --db "<application database>" \
  --case-id <existing workspace id> \
  --backup-dir "<new backup directory>"
```

The command requires an existing database, case settings, and a new backup
directory. It snapshots the complete SQLite database and separately exports
the selected workspace settings before constructing services or writing
inventory rows. It then prompts for application credentials and uses the
content-blind intake service. It does not create proposals, promote inventory,
or infer classifications from old labels, paths, learned patterns, or anchors.
The intake batch is idempotent for files already present at the same paths.

If interrupted or if the result is unacceptable, stop the application and
restore `database-before-backfill.sqlite3` from the backup directory as the
application database. Keep the settings export with the backup for independent
inspection; the database snapshot already contains those settings. Never
restore over the source corpus.

## Acceptance boundary

The first corpus acceptance requires a dry-run report of 730 PDFs and a
successful intake batch with `files_seen == 730`. Record the returned batch ID
and counts. The second 4,284-file tree is not included in that first run. The
corpus paths must be confirmed by the operator before either run; no live corpus
is bundled with this repository, so source-path and runtime acceptance cannot
be claimed from tests alone.
