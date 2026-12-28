"""Synchronize packaged SDK schema copies from the canonical contracts directory."""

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

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source_files = {path.name: path.read_bytes() for path in SOURCE.glob("*.json")}
    if not source_files:
        print("No canonical JSON schemas found.", file=sys.stderr)
        return 1
    failed = False
    for target in TARGETS:
        target_files = {path.name: path.read_bytes() for path in target.glob("*.json")} if target.exists() else {}
        if args.check:
            if target_files != source_files:
                missing = sorted(set(source_files) - set(target_files))
                extra = sorted(set(target_files) - set(source_files))
                changed = sorted(name for name in set(source_files) & set(target_files) if source_files[name] != target_files[name])
                print(f"Schema bundle out of sync: {target} (missing={missing}, extra={extra}, changed={changed})")
                failed = True
        else:
            target.mkdir(parents=True, exist_ok=True)
            for name, content in source_files.items():
                (target / name).write_bytes(content)
    if args.check and not failed:
        print("Both SDK schema bundles match contracts/v1.")
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
