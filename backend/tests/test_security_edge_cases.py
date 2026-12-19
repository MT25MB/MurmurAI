"""Security edge-case tests for Murmur AI.

Probes the boundaries of the safety, SSRF, origin, and secret-handling
controls to confirm no bypass exists even when an attacker controls model
output or configuration.
"""

from __future__ import annotations

import io
import json
import threading
from urllib.request import Request

from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from agent.screen_diff import ScreenVerdict, verify_action
from tools import tool_recipes
from tools.tool_recipes import Recipe, validate_recipe, _ValidatingRedirect, execute_recipe
from tools.safety import SafetyGate


# ---------------------------------------------------------------------------
# screen_diff.verify_action: explicit "no visual change" expectation
# ---------------------------------------------------------------------------

def _png(color: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (10, 10), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_verify_action_expects_no_change_allows_static():
    """When the model explicitly expects no visual change, a static screen is
    marked satisfied instead of triggering a spurious recovery."""
    before = _png((10, 20, 30))
    after = _png((10, 20, 30))  # identical
    result = verify_action("scroll", before, after, expected="no visual change")
    assert result["satisfied"] is True
    assert result["verdict"] == ScreenVerdict.NO_CHANGE


def test_verify_action_without_expectation_rejects_static_for_click():
    """A click with no expected-no-change phrase and no pixel diff is not
    satisfied, feeding a recovery hint."""
    before = _png((10, 20, 30))
    after = _png((10, 20, 30))  # identical
    result = verify_action("click", before, after)
    assert result["satisfied"] is False
    assert result["changed"] is False


def test_verify_action_detects_real_change():
    """A genuinely changed screen is marked satisfied."""
    before = _png((10, 20, 30))
    after = _png((200, 50, 80))  # clearly different
    result = verify_action("click", before, after)
    assert result["satisfied"] is True
    assert result["changed"] is True


def test_verify_action_error_verdict_is_satisfied():
    """A diff error (corrupt screenshot) does not block the loop."""
    result = verify_action("click", b"not-a-png", b"also-not-a-png")
    assert result["satisfied"] is True
    assert result["verdict"] == ScreenVerdict.ERROR


# ---------------------------------------------------------------------------
# tool_recipes: redirect SSRF protection
# ---------------------------------------------------------------------------

def test_validating_redirect_blocks_http():
    """An allowed https domain must not redirect to http/loopback."""
    handler = _ValidatingRedirect(("example.com",))
    req = MagicMock()
    # newurl is what matters for validation
    result = handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1/metadata")
    assert result is None  # redirect refused


def test_validating_redirect_blocks_different_domain():
    """A redirect to a domain not in the allowlist is refused."""
    handler = _ValidatingRedirect(("example.com",))
    req = MagicMock()
    result = handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/metadata")
    assert result is None  # redirect refused


def test_validating_redirect_allows_same_domain_https():
    """Same-domain https redirects are allowed."""
    handler = _ValidatingRedirect(("example.com",))
    req = Request("https://example.com/lookup", method="GET")
    result = handler.redirect_request(req, None, 302, "Found", {}, "https://example.com/next")
    assert result is not None  # redirect followed


def test_recipe_non_https_rejected():
    """Non-https recipe URLs are rejected at validation."""
    assert validate_recipe({
        "id": "bad",
        "description": "bad",
        "domains": ["example.com"],
        "steps": [{"get": "http://example.com/lookup", "keep": {"answer": "$.result"}}],
        "say": "{answer}",
        "enabled": True,
    }) is None


def test_recipe_headers_auth_rejected():
    """Recipes cannot inject custom headers or auth."""
    assert validate_recipe({
        "id": "bad2",
        "description": "bad",
        "domains": ["example.com"],
        "steps": [{"get": "https://example.com/lookup", "headers": {"X": "1"}, "keep": {"answer": "$.result"}}],
        "say": "{answer}",
        "enabled": True,
    }) is None


# ---------------------------------------------------------------------------
# secret vault: values never leak into status/diagnostics
# ---------------------------------------------------------------------------

def test_secret_status_payload_excludes_values(tmp_path, monkeypatch):
    """secret_status_payload reports names/states only, never values."""
    import security.secret_vault as vault

    monkeypatch.setattr(vault, "VAULT_DIR", tmp_path)
    monkeypatch.setattr(vault, "NAMES_PATH", tmp_path / "secret_names.json")
    monkeypatch.setattr(vault, "FALLBACK_PATH", tmp_path / "secrets.enc.json")
    monkeypatch.setattr(vault, "FALLBACK_KEY_PATH", tmp_path / "secrets.key")
    vault.reset()

    vault.set_secret("api_key", "sk-super-secret-value-12345")

    payload = vault.secret_status_payload()
    text = json.dumps(payload)
    assert "sk-super-secret-value-12345" not in text
    assert "api_key" in text
    assert any(s["name"] == "api_key" and s["state"] == "configured" for s in payload["secrets"])


def test_get_secret_never_returned_by_configured_secrets(tmp_path, monkeypatch):
    """configured_secrets returns names + state, never the secret value."""
    import security.secret_vault as vault

    monkeypatch.setattr(vault, "VAULT_DIR", tmp_path)
    monkeypatch.setattr(vault, "NAMES_PATH", tmp_path / "secret_names.json")
    monkeypatch.setattr(vault, "FALLBACK_PATH", tmp_path / "secrets.enc.json")
    monkeypatch.setattr(vault, "FALLBACK_KEY_PATH", tmp_path / "secrets.key")
    vault.reset()

    vault.set_secret("token", "secret-value-xyz")
    listed = vault.configured_secrets()
    assert all("value" not in item and "secret-value-xyz" not in json.dumps(item) for item in listed)


# ---------------------------------------------------------------------------
# file operations: path traversal is gated behind confirmation
# ---------------------------------------------------------------------------

def test_manage_files_destructive_ops_require_confirmation():
    """write/delete/overwrite always require confirmation regardless of path."""
    safety = SafetyGate()
    assert safety.file_operation_requires_confirmation("write", "../../../etc/evil.txt") is True
    assert safety.file_operation_requires_confirmation("delete", "../../secret/key") is True
    assert safety.file_operation_requires_confirmation("overwrite", "~/safe.txt") is True
    # read is intentionally not destructive (no confirmation required)
    assert safety.file_operation_requires_confirmation("read", "../../../etc/passwd") is False


# ---------------------------------------------------------------------------
# WebSocket origin validation: no bypass via case or trailing slash
# ---------------------------------------------------------------------------

def test_origin_allowed_case_insensitive_and_trailing_slash():
    from main import _origin_allowed

    assert _origin_allowed("HTTP://LOCALHOST:1420/") is True
    assert _origin_allowed("http://localhost:1420/") is True
    assert _origin_allowed("http://evil.com") is False
    assert _origin_allowed("http://localhost:9999") is False


# ---------------------------------------------------------------------------
# confirmation single-use: replay refused
# ---------------------------------------------------------------------------

def test_confirmation_single_use_refuses_replay():
    from tools.event_bus import tool_bus

    tool_bus._pending.clear()
    tool_bus._resolved.clear()
    rid = "replay-test-id"
    done = threading.Event()
    tool_bus._pending[rid] = (done, {"approved": False})
    assert tool_bus.resolve_confirmation(rid, True) is True
    assert tool_bus.resolve_confirmation(rid, True) is False  # replay refused
