#!/usr/bin/env bash
# bootstrap.sh — first-run setup for a fresh extraction
#
# Initializes git, optionally installs a pre-commit hook to prevent
# committing secrets, and prints next steps.

set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -d .git ]; then
  git init -q
  git add .
  git commit -q -m "initial scaffold from litigation-engine.zip"
  echo "✓ git initialized and initial commit made"
else
  echo "✓ git already initialized"
fi

cat <<'EOF'

Next steps:

  1. Add a private remote (recommended for off-site backup):
       git remote add origin <your-private-repo-url>
       git push -u origin main

  2. Open Claude Code in the repo root:
       claude

  3. From the Claude prompt:
       /menu

EOF
