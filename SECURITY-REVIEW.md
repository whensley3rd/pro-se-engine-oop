# Security review

R057 review of the OOP repository, 2026-10-21. This records the current
repository state, not a security certification. The checkout is shallow, so
available history cannot establish that older, unavailable commits contained
no sensitive data. No secret values or case identifiers are reproduced here.

| Area | Status and evidence |
| --- | --- |
| Case data in Git | **Open.** `.gitignore` has no case-data exclusions such as `*.xlsx` or the correspondence, discovery, and exhibits trees. The tracked tree includes a case-specific issue-note filename containing a docket identifier; a pattern scan also matched case-number-shaped strings in 33 text files, which is not a count of real case data. Keep workspaces outside the checkout and add exclusions; review tracked material and history before public use. |
| Portal captures | **Review needed.** No raw-capture persistence was found in the application. However, `tests/fixtures/roa_live_layout.html` is described in commit metadata as derived from a live portal page and contains phone-shaped text. Whether it is real or sanitized is unverified. |
| Application logs | **Partial.** `main.py:73–75` configures the log path. `src/container/notifying.py:96–101` logs numeric case and run IDs, a count, exception type, and exception message. No tracked log files or party names, filenames, or document content in the application logging calls reviewed were found. `.gitignore` does not exclude logs. Review whether case-linked identifiers and exception text should be logged, and exclude logs from Git. |
| `local-login.json` | **Open — plaintext password.** `src/container/local_login.py:33–37` writes the generated `--no-login` password directly to JSON; `main.py:82–83` uses that file beside the database. Remove this persistence or replace it with a secure credential-store design. |
| Credential-file exclusions | **Open.** `.gitignore` does not exclude `local-login.json`, `credentials.json`, `gmail_token.json`, `token.json`, or `.env*`. No such credential-named files were found in the tracked tree, but files created inside the checkout could be committed. Add explicit exclusions; ignore rules do not remove files already tracked. |
| `PRO_SE_ENGINE_MASTER_KEY` | **Closed for reviewed handling.** `src/features/notify.py:83–85` reads the key from the environment; notification passwords are encrypted using Fernet with a PBKDF2-HMAC-SHA256-derived key (`src/features/notify.py:323–338`). No key logging or persistence was found. |
| SQL parameterization | **Closed for reviewed queries.** User-controlled values are bound as SQLite parameters (for example, `src/features/auth.py:100–104` and `113–117`). Reviewed dynamic fragments are constants/column lists. |
| YAML loading | **Closed for reviewed loading.** `src/features/catalog_engine.py:596` uses `yaml.safe_load`. |
| `copilot/remove-credentials` | **No unique commits found.** The remote branch points to `dc0ba2c`, and that head appears in the remote `main` commit history. |

### Follow-up fixes

Keep the fixes separate from this audit: one PR for case/credential/log
exclusions and review or sanitization of case-derived fixtures; another for
removing or securely redesigning plaintext `local-login.json` persistence.
The open findings and incomplete history review mean R057 remains partially
audited.
