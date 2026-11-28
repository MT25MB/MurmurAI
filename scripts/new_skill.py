#!/usr/bin/env python3
"""Scaffold a strict, declarative .murmur-skill pack and a unit test stub.

Usage:
    python scripts/new_skill.py "DaVinci Resolve"

Creates:
    ~/.murmur-ai/skills/<slug>.murmur-skill   (ready-to-edit strict JSON)
    backend/tests/test_<slug>_skill.py        (test stub)

The generated pack is data-only: hotkeys, UI hints and plain-language steps.
Commands, script paths and prompt-injection text are rejected at load time.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USER_PACKS = Path.home() / ".murmur-ai" / "skills"
TESTS = ROOT / "backend" / "tests"
SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(app_name: str) -> str:
    slug = SLUG_RE.sub("_", app_name.strip().lower()).strip("_")
    if not slug:
        raise ValueError("App name must contain letters or digits.")
    if not re.match(r"^[a-z]", slug):
        slug = "app_" + slug
    return slug[:40]


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or not args[0].strip():
        print("Usage: python scripts/new_skill.py <app_name>", file=sys.stderr)
        return 2
    app_name = args[0].strip()
    try:
        slug = slugify(app_name)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    USER_PACKS.mkdir(parents=True, exist_ok=True)
    TESTS.mkdir(parents=True, exist_ok=True)
    pack_path = USER_PACKS / f"{slug}.murmur-skill"
    test_path = TESTS / f"test_{slug}_skill.py"

    template = {
        "name": app_name,
        "app_identifiers": [app_name],
        "version": "1.0.0",
        "hotkeys": {
            "save": "ctrl+s",
            "undo": "ctrl+z",
        },
        "ui_hints": {
            "canvas": "the main editing area",
        },
        "safe_workflows": {
            "start a new project": ["open the File menu", "choose New"],
        },
    }
    test_stub = f'''"""Generated stub for the {app_name} skill pack.

Replace the placeholder assertions with checks for your pack's hotkeys and
workflows, then run: python -m pytest backend/tests/test_{slug}_skill.py -q
"""

from skills.pack_loader import validate_strict_pack


PACK = {json.dumps(template, indent=4)}


def test_{slug}_pack_is_strictly_valid():
    pack = validate_strict_pack(PACK)
    assert pack is not None
    assert pack.name == "{app_name}"
    assert pack.hotkeys["save"] == "ctrl+s"
'''

    for path in (pack_path, test_path):
        if path.exists():
            print(f"Refusing to overwrite existing file: {path}", file=sys.stderr)
            return 1

    pack_path.write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
    test_path.write_text(test_stub, encoding="utf-8")
    print(f"Created {pack_path}")
    print(f"Created {test_path}")
    print("Edit the pack, then say 'reload skill packs' to pick up changes live.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
