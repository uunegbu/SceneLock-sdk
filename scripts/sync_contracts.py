"""Synchronize canonical JSON contracts into the Python and TypeScript packages."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "contracts" / "v1"
TARGETS = [
    ROOT / "packages" / "python" / "src" / "scenelock" / "contracts" / "v1",
    ROOT / "packages" / "typescript" / "contracts" / "v1",
]


def _files(root: Path) -> dict[Path, bytes]:
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*.json")}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source_files = _files(SOURCE)
    if not source_files:
        print("No canonical JSON schemas found.", file=sys.stderr)
        return 1
    failed = False
    for target in TARGETS:
        target_files = _files(target) if target.exists() else {}
        if args.check:
            missing = sorted(str(path) for path in set(source_files) - set(target_files))
            extra = sorted(str(path) for path in set(target_files) - set(source_files))
            changed = sorted(str(path) for path in set(source_files) & set(target_files)
                             if source_files[path] != target_files[path])
            if missing or extra or changed:
                print(f"Schema bundle out of sync: {target} (missing={missing}, extra={extra}, changed={changed})")
                failed = True
        else:
            target.mkdir(parents=True, exist_ok=True)
            for relative, content in source_files.items():
                destination = target / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(content)
            for relative in set(target_files) - set(source_files):
                (target / relative).unlink()
    if args.check and not failed:
        print("Both SDK schema bundles match contracts/v1, including nested versions.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
