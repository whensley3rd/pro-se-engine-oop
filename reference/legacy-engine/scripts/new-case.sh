#!/usr/bin/env bash
# Scaffold a new case directory.
# Usage: ./scripts/new-case.sh <CASENO> "<Case Name>" "<Court>"
# Example: ./scripts/new-case.sh 25CVD001234 "Doe v. Roe" "Wake County District Court"

set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "Usage: $0 <CASENO> [\"Case Name\"] [\"Court\"]"
  exit 1
fi

CASENO="$1"
CASENAME="${2:-<Case Name>}"
COURT="${3:-<Court>}"
DATE=$(date +%Y-%m-%d)

ROOT="cases/$CASENO"

if [ -d "$ROOT" ]; then
  echo "Case folder $ROOT already exists. Aborting."
  exit 1
fi

# Copy the template so the tree can never drift from cases/_TEMPLATE.
TEMPLATE="cases/_TEMPLATE"
if [ ! -d "$TEMPLATE" ]; then
  echo "Template $TEMPLATE not found. Run from the repo root."
  exit 1
fi
cp -r "$TEMPLATE" "$ROOT"
# The template README describes the template itself, not this case.
rm -f "$ROOT/README.md"

cat > "$ROOT/CLAUDE.md" <<EOF
# Case CLAUDE.md — $CASENAME

**Case:** $CASENO · $COURT
**Operator:** Plaintiff/Defendant, pro se
**Last anchor update:** $DATE

---

## LOAD ORDER FOR THIS CASE

1. This file
2. \`../../LESSONS_LEARNED.md\` (engine-level — already loaded)
3. \`ledger.xlsx\` — read live every session before citing any fact
4. Relevant skills only when needed (\`hearing-prep\`, \`nc-rcp\`, etc.)

---

## PARTIES & PERSONNEL

- **Plaintiff:**
- **Defendant:**
- **Judge:**
- **Clerk:**
- **Opposing counsel:**

---

## FROZEN ANCHORS (do not redraft; conform to)

(Add as the case develops. Examples: dates that govern, dollar amounts, exhibit scheme once filed, key sworn statements.)

---

## CASE CENTER OF GRAVITY

(The 3–5 anchors every argument ties back to.)

---

## LANGUAGE DISCIPLINE

(Case-specific binding terminology — terms to use, terms to avoid.)

---

## PROCEDURAL POSTURE — DO NOT MISS

(Things that have happened that change available moves: amended orders, mooted asks, prior rulings.)

---

## KEY LEGAL AUTHORITIES

(Verify each before each use via \`/cite-check\`.)

---

## DO NOT DO THESE (case-specific)

(Failure modes specific to this case.)
EOF

echo "Created $ROOT"
echo "Next steps:"
echo "  1. Edit $ROOT/CLAUDE.md with parties, judge, and any frozen anchors"
echo "  2. Place an empty ledger.xlsx using schema from .claude/skills/chronological-ledger/SKILL.md"
echo "  3. Run /intake for each existing document"
