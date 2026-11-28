"""Declarative app workflow packs (.murmur-skill).

Packs contain hotkeys, UI terminology and plain-language workflow hints only.
They never carry code, commands, URLs or file paths, so importing one cannot
execute anything. User packs use a strict schema (``scripts/new_skill.py``
scaffolds it) and all text is run through the shared prompt-injection filter
before it reaches a model.

A small watcher reloads user packs atomically when their files change, so an app
workflow can be iterated on without restarting Murmur AI.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("murmur_ai.skills.pack_loader")

BUILTIN_DIR = Path(__file__).resolve().parent / "packs"
USER_PACKS_DIR = Path.home() / ".murmur-ai" / "skills"
FORBIDDEN_KEYS = {
    "script", "command", "exec", "execute", "run", "code", "shell", "bash",
    "url", "http", "path", "file", "env", "token", "key", "secret",
    "subprocess", "os", "eval", "import", "module", "binary", "program",
}
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")

# Strict .murmur-skill schema (all keys required, no others allowed).
STRICT_REQUIRED = frozenset({
    "name", "app_identifiers", "version", "hotkeys", "ui_hints", "safe_workflows",
})
_HOTKEY_RE = re.compile(
    r"^(?:(?:ctrl|alt|shift|meta|win|cmd|super)\+){0,4}"
    r"(?:[a-z]|[0-9]|f[1-9]|f1[0-2]|enter|escape|esc|tab|space|delete|backspace|home|end|up|down|left|right)$",
    re.IGNORECASE,
)
# Anything that looks like a command, path or script is rejected in strict text.
_UNSAFE_TEXT_RE = re.compile(
    r"[;`$]{1}|&&|\|\||[|<>\\]|\$\(|\`|/"
    r"|\b(?:os\.system|subprocess|Popen|eval\(|exec\(|import\s+\w+|__import__)\b"
    r"|\b(?:rm|del|curl|wget|powershell|cmd\.exe|bash|sh)\s+-"
    r"|\.(?:exe|bat|cmd|ps1|sh|py|js|vbs|dll|so)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SkillPack:
    id: str
    app_name: str
    hotkeys: dict[str, str] = field(default_factory=dict)
    terminology: dict[str, str] = field(default_factory=dict)
    prompt_context: str = ""
    source: str = "builtin"
    # Strict schema fields (legacy built-ins leave these at defaults).
    name: str = ""
    app_identifiers: tuple[str, ...] = ()
    version: str = ""
    ui_hints: dict[str, str] = field(default_factory=dict)
    safe_workflows: dict[str, str] = field(default_factory=dict)


def sanitize_text(text: str) -> str:
    from agent.prompt_guard import strip_override_lines

    return strip_override_lines(str(text or ""))[:1000]


def _safe_strict_text(
    value: Any, max_len: int = 200, allow_exe: bool = False
) -> str | None:
    """Return sanitized strict text, or None when the value is unsafe."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > max_len:
        return None
    cleaned = sanitize_text(text)
    if cleaned.strip() != text:
        return None  # an override line was removed: reject the whole pack
    if allow_exe:
        # Process identifiers such as "app.exe" are legitimate window matches.
        text_for_check = text.replace(".exe", "").replace(".EXE", "")
    else:
        text_for_check = text
    if _UNSAFE_TEXT_RE.search(text_for_check):
        return None
    return text


def validate_strict_pack(raw: Any, source: str = "user") -> SkillPack | None:
    """Validate a strict ``.murmur-skill`` document; reject anything executable."""
    if not isinstance(raw, dict):
        return None
    keys = set(raw)
    if keys != STRICT_REQUIRED:
        return None
    for key in keys:
        if str(key).lower() in FORBIDDEN_KEYS:
            return None

    name = _safe_strict_text(raw["name"], 60)
    version = _safe_strict_text(raw["version"], 20)
    if not name or not version or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", version):
        return None

    identifiers_raw = raw["app_identifiers"]
    if not isinstance(identifiers_raw, list) or not 1 <= len(identifiers_raw) <= 8:
        return None
    identifiers: list[str] = []
    for item in identifiers_raw:
        cleaned = _safe_strict_text(item, 80, allow_exe=True)
        if not cleaned:
            return None
        identifiers.append(cleaned)

    hotkeys_raw = raw["hotkeys"]
    ui_raw = raw["ui_hints"]
    workflows_raw = raw["safe_workflows"]
    if not all(isinstance(value, dict) for value in (hotkeys_raw, ui_raw, workflows_raw)):
        return None
    if max(len(hotkeys_raw), len(ui_raw), len(workflows_raw)) > 40:
        return None

    hotkeys: dict[str, str] = {}
    for action, combo in hotkeys_raw.items():
        key = _safe_strict_text(action, 40)
        if not key or not isinstance(combo, str) or not _HOTKEY_RE.fullmatch(combo.strip()):
            return None
        hotkeys[key] = combo.strip().lower()

    hints: dict[str, str] = {}
    for label, hint in ui_raw.items():
        key = _safe_strict_text(label, 40)
        value = _safe_strict_text(hint, 160)
        if not key or not value:
            return None
        hints[key] = value

    workflows: dict[str, str] = {}
    for label, steps in workflows_raw.items():
        key = _safe_strict_text(label, 40)
        if not key:
            return None
        if isinstance(steps, list):
            if not 1 <= len(steps) <= 12:
                return None
            parts = [_safe_strict_text(step, 120) for step in steps]
            if any(not part for part in parts):
                return None
            value = "; then ".join(parts)  # type: ignore[arg-type]
        else:
            value = _safe_strict_text(steps, 400)
        if not value:
            return None
        workflows[key] = value

    pack_id = _SLUG_RE.sub("_", name.lower()).strip("_")[:40]
    if not _ID_RE.match(pack_id):
        return None
    context = " ".join(
        [f"App profile: {name}.", *[f"{k}: {v}" for k, v in list(hints.items())[:6]],
         *[f"Workflow {k}: {v}" for k, v in list(workflows.items())[:3]]]
    )[:1000]
    return SkillPack(
        id=pack_id,
        app_name=name,
        hotkeys=hotkeys,
        terminology=dict(hints),
        prompt_context=context,
        source=source,
        name=name,
        app_identifiers=tuple(identifiers),
        version=version,
        ui_hints=dict(hints),
        safe_workflows=dict(workflows),
    )


def validate_pack(raw: Any, source: str = "builtin") -> SkillPack | None:
    """Validate a built-in (legacy) pack. User packs use ``validate_strict_pack``."""
    if not isinstance(raw, dict):
        return None
    for key in raw:
        if str(key).lower() in FORBIDDEN_KEYS:
            return None
    pack_id = str(raw.get("id", "")).strip()
    if not _ID_RE.match(pack_id):
        return None
    hotkeys = raw.get("hotkeys") or {}
    terminology = raw.get("terminology") or {}
    if not isinstance(hotkeys, dict) or not isinstance(terminology, dict):
        return None
    if len(hotkeys) > 40 or len(terminology) > 40:
        return None
    clean_hotkeys = {
        sanitize_text(k)[:40]: sanitize_text(v)[:60]
        for k, v in hotkeys.items()
        if isinstance(k, str) and isinstance(v, str)
    }
    clean_terms = {
        sanitize_text(k)[:40]: sanitize_text(v)[:120]
        for k, v in terminology.items()
        if isinstance(k, str) and isinstance(v, str)
    }
    return SkillPack(
        id=pack_id,
        app_name=sanitize_text(str(raw.get("app_name", pack_id)))[:60],
        hotkeys=clean_hotkeys,
        terminology=clean_terms,
        prompt_context=sanitize_text(raw.get("prompt_context", ""))[:1000],
        source=source,
    )


def _read_pack(path: Path, source: str) -> SkillPack | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read skill pack %s: %s", path, exc)
        return None
    if source == "user" or path.suffix.lower() == ".murmur-skill":
        return validate_strict_pack(raw, source)
    return validate_pack(raw, source)


def _load_packs_from_disk(user_dir: Path | None = None) -> dict[str, SkillPack]:
    packs: dict[str, SkillPack] = {}
    for path in sorted(BUILTIN_DIR.glob("*.json")):
        pack = _read_pack(path, "builtin")
        if pack:
            packs[pack.id] = pack
    user_root = user_dir if user_dir is not None else USER_PACKS_DIR
    if user_root.exists():
        for path in sorted(user_root.glob("*.murmur-skill")):
            pack = _read_pack(path, "user")
            if pack:
                packs[pack.id] = pack
    return packs


class SkillPackWatcher:
    """Atomically swaps a cached pack snapshot when user pack files change."""

    def __init__(self, user_dir: Path | None = None) -> None:
        self.user_dir = user_dir
        self._lock = threading.RLock()
        self._packs: dict[str, SkillPack] = _load_packs_from_disk(user_dir)
        self._signature = self._signature_of_disk()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def _signature_of_disk(self) -> tuple:
        root = self.user_dir if self.user_dir is not None else USER_PACKS_DIR
        if not root.exists():
            return ()
        items = []
        for path in sorted(root.glob("*.murmur-skill")):
            try:
                stat = path.stat()
                items.append((str(path), stat.st_mtime_ns, stat.st_size))
            except OSError:
                continue
        return tuple(items)

    def packs(self) -> dict[str, SkillPack]:
        """Return the current immutable-by-convention snapshot."""
        with self._lock:
            return self._packs

    def refresh(self) -> bool:
        """Reload if user packs changed; return True when the snapshot changed."""
        signature = self._signature_of_disk()
        with self._lock:
            if signature == self._signature:
                return False
            self._packs = _load_packs_from_disk(self.user_dir)
            self._signature = signature
            logger.info("Reloaded %d skill pack(s)", len(self._packs))
            return True

    def force_reload(self) -> dict[str, SkillPack]:
        """Reload now and return the fresh snapshot."""
        with self._lock:
            self._signature = self._signature_of_disk()
            self._packs = _load_packs_from_disk(self.user_dir)
            return self._packs

    def list_spoken(self) -> str:
        packs = self.packs()
        if not packs:
            return "No app skill packs are installed."
        names = ", ".join(sorted(pack.name or pack.app_name for pack in packs.values()))
        return f"Installed skill packs: {names}."

    def start(self, interval_s: float = 2.0) -> None:
        """Start a daemon poller; safe to call more than once."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._poll, args=(interval_s,), name="skill-pack-watcher", daemon=True
            )
            self._thread.start()

    def _poll(self, interval_s: float) -> None:
        while not self._stop.wait(max(0.2, interval_s)):
            try:
                self.refresh()
            except Exception:  # pragma: no cover - watcher must never crash
                logger.debug("Skill pack watcher refresh failed", exc_info=True)

    def stop(self) -> None:
        self._stop.set()


# Lazy so importing this module never loads packs (or triggers agent imports).
_watcher: SkillPackWatcher | None = None


def get_watcher() -> SkillPackWatcher:
    global _watcher
    if _watcher is None:
        _watcher = SkillPackWatcher()
    return _watcher


def load_packs() -> dict[str, SkillPack]:
    """Return the current (hot-reloaded) pack snapshot."""
    watcher = get_watcher()
    watcher.refresh()
    return watcher.packs()


def reload_packs() -> dict[str, SkillPack]:
    """Force a pack reload, used by the voice command."""
    return get_watcher().force_reload()


def app_context(packs: dict[str, SkillPack], window_title: str, limit: int = 600) -> str:
    """Return bounded prompt context for the app named in a window title."""
    title = (window_title or "").lower()
    matched = [pack for pack in packs.values() if (pack.name or pack.app_name).lower() in title]
    if not matched:
        return ""
    pack = matched[0]
    lines = [f"App profile: {pack.name or pack.app_name}."]
    if pack.prompt_context:
        lines.append(pack.prompt_context)
    if pack.terminology:
        terms = "; ".join(f"{k} = {v}" for k, v in list(pack.terminology.items())[:6])
        lines.append(f"Terminology: {terms}")
    if pack.hotkeys:
        keys = "; ".join(f"{k} = {v}" for k, v in list(pack.hotkeys.items())[:6])
        lines.append(f"Useful shortcuts: {keys}")
    return "\n".join(lines)[:limit]


SKILL_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_skill_packs",
            "description": "List available declarative app workflow packs and their shortcuts.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reload_skill_packs",
            "description": "Reload app skill packs from disk without restarting Murmur AI.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
]


def handle_skill_tool(name: str, arguments: dict) -> str | None:
    if name == "list_skill_packs":
        watcher = get_watcher()
        return watcher.list_spoken()
    if name == "reload_skill_packs":
        packs = reload_packs()
        return f"Reloaded {len(packs)} skill pack{'s' if len(packs) != 1 else ''}."
    return None
