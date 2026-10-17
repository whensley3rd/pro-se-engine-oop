"""Print the shared rules for Claude Code and Codex UserPromptSubmit hooks."""

from pathlib import Path
import sys


def main() -> int:
    try:
        rules = Path(__file__).with_name("guardrails.md").read_text(encoding="utf-8")
        if not rules.strip():
            raise ValueError("guardrails.md is empty")
    except (OSError, ValueError) as error:
        print(f"Guardrails unavailable: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(rules)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
