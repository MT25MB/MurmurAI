"""Audit regressions: companion session lifetime, origin guard, audio bounds
and the uninstall data wipe."""

from __future__ import annotations

import base64
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from remote import companion_server as companion
from system.uninstall import run_cleanup


# ---- pairing lifetime -------------------------------------------------------

def test_pin_rotation_keeps_paired_sessions():
    """A new spoken PIN must not log out an already paired phone."""
    manager = companion.PairingManager()
    token = manager.verify(manager.rotate(), "192.168.1.20")
    assert token

    manager.rotate()

    assert manager.validate_token(token, "192.168.1.20") is True


# ---- WebSocket origin guard -------------------------------------------------

def test_websocket_rejects_foreign_origin(monkeypatch):
    monkeypatch.setattr(companion, "pairing", companion.PairingManager())
    lan = TestClient(companion.app, client=("192.168.1.20", 4444))
    with pytest.raises(WebSocketDisconnect) as denied:
        with lan.websocket_connect(
            "/remote/ws", headers={"origin": "http://evil.example"}
        ) as ws:
            ws.receive_json()
    assert denied.value.code == 1008


def test_websocket_accepts_same_origin(monkeypatch):
    manager = companion.PairingManager()
    manager.rotate()
    monkeypatch.setattr(companion, "pairing", manager)
    lan = TestClient(companion.app, client=("192.168.1.20", 4444))
    with lan.websocket_connect(
        "/remote/ws", headers={"origin": "http://testserver"}
    ) as ws:
        assert ws.receive_json()["type"] == "pairing_required"


# ---- audio bounds -----------------------------------------------------------

def test_audio_payload_is_size_capped(monkeypatch):
    monkeypatch.setattr(companion, "MAX_AUDIO_B64_CHARS", 16)

    assert companion._decode_audio("A" * 32) is None
    assert companion._decode_audio("not base64!!") is None
    assert companion._decode_audio(base64.b64encode(b"hello").decode()) == b"hello"


# ---- uninstall wipe ---------------------------------------------------------

def test_clear_data_removes_secret_vault_and_history(tmp_path):
    root = tmp_path / ".murmur-ai"
    root.mkdir()
    for name in ("secrets.enc.json", "secrets.key", "secret_names.json", "undo_journal.json"):
        (root / name).write_text("x", encoding="utf-8")
    for name in ("checkpoints", "sessions"):
        (root / name).mkdir()
        (root / name / "entry.json").write_text("x", encoding="utf-8")
    (root / "config.json").write_text(
        json.dumps({"clear_data_on_uninstall": True}), encoding="utf-8"
    )
    (root / "models").mkdir()
    (root / "models" / "big.bin").write_text("x", encoding="utf-8")

    run_cleanup(home=tmp_path, apply=True)

    assert not (root / "secrets.enc.json").exists()
    assert not (root / "secrets.key").exists()
    assert not (root / "secret_names.json").exists()
    assert not (root / "undo_journal.json").exists()
    assert not (root / "checkpoints").exists()
    assert not (root / "sessions").exists()
    # Model weights are never removed.
    assert (root / "models" / "big.bin").exists()
