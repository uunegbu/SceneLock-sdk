#!/usr/bin/env python3
"""Check relative Markdown links in the public SDK documentation."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MARKDOWN = [
    ROOT / "README.md",
    ROOT / "packages" / "python" / "README.md",
    ROOT / "packages" / "typescript" / "README.md",
    *sorted((ROOT / "docs").rglob("*.md")),
]
LINK = re.compile(r"!?\[[^\]]*\]\((?:<([^>]+)>|([^\s)]+))(?:\s+[^)]*)?\)")


def check_file(path: Path) -> list[str]:
    errors: list[str] = []
    in_fence = False
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith(("\x60\x60\x60", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in LINK.finditer(line):
            target = match.group(1) or match.group(2) or ""
            parsed = urlsplit(target)
            if not parsed.path or parsed.scheme or target.startswith("//"):
                continue
            local = (path.parent / unquote(parsed.path)).resolve()
            if not local.exists():
                errors.append(f"{path.relative_to(ROOT)}:{line_number}: missing link target {parsed.path}")
    return errors


def main() -> int:
    errors = [error for path in MARKDOWN if path.is_file() for error in check_file(path)]
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Checked relative Markdown links in {len(MARKDOWN)} documentation files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
