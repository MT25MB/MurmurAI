"""Contract test: WebSocket message type literals must match between Python and TypeScript.

The HUD (src/lib/websocket.ts) and the sidecar (backend/agent/state.py) mirror
the same ClientMessage / ServerMessage union types. This test fails if they
drift apart, which would cause silent runtime failures at the WebSocket boundary.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import get_args

import pytest

ROOT = Path(__file__).resolve().parents[2]  # repo root (backend/tests/..)
TS_PATH = ROOT / "src" / "lib" / "websocket.ts"

sys.path.insert(0, str(ROOT))

from agent.state import ClientMessage, ServerMessage  # noqa: E402


def _python_literal_values(model) -> set[str]:
    """Extract the string Literal values from a Pydantic model's `type` field."""
    field = model.model_fields["type"]
    annotation = field.annotation
    return set(get_args(annotation))


def _ts_literal_values(ts_text: str, union_name: str) -> set[str]:
    """Extract type literal strings from a TypeScript exported type union."""
    # Match from `export type X =` up to the next `export ` declaration
    # (or end of file), so a comment between two type unions doesn't bleed
    # one block into the other, and function bodies after the type don't
    # contribute stray `type: "..."` matches.
    pattern = rf"export type {union_name}\s*=\s*(.*?)(?=\nexport |\Z)"
    match = re.search(pattern, ts_text, re.DOTALL)
    if not match:
        raise AssertionError(f"Could not find TypeScript type {union_name}")
    block = match.group(1)
    return set(re.findall(r'type:\s*"([^"]+)"', block))


@pytest.fixture(scope="module")
def ts_text() -> str:
    if not TS_PATH.exists():
        pytest.skip(f"{TS_PATH} not found")
    return TS_PATH.read_text(encoding="utf-8")


def test_client_message_types_match(ts_text: str) -> None:
    py = _python_literal_values(ClientMessage)
    ts = _ts_literal_values(ts_text, "ClientMessage")
    assert py == ts, (
        f"ClientMessage type mismatch:\n"
        f"  Python-only: {sorted(py - ts)}\n"
        f"  TS-only:     {sorted(ts - py)}\n"
        f"  Python:      {sorted(py)}\n"
        f"  TS:          {sorted(ts)}"
    )


def test_server_message_types_match(ts_text: str) -> None:
    py = _python_literal_values(ServerMessage)
    ts = _ts_literal_values(ts_text, "ServerMessage")
    assert py == ts, (
        f"ServerMessage type mismatch:\n"
        f"  Python-only: {sorted(py - ts)}\n"
        f"  TS-only:     {sorted(ts - py)}\n"
        f"  Python:      {sorted(py)}\n"
        f"  TS:          {sorted(ts)}"
    )
