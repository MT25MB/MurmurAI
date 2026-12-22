"""Write-ahead journal for GUI input actions.

Every input action is written to disk (append + fsync) BEFORE it runs and
settled after verification. If the process dies or the task is interrupted
mid-action, the record stays ``dispatched`` (or ``uncertain``): the next task
marks it as notified, tells the user what might have happened, and never
replays it automatically.

This mirrors NOCA's interrupted-step reconciliation: an action with an unknown
outcome is reconciled with the person, not repeated.

Journal writes fail silently: journaling is a safety aid, never a requirement
for acting. If the disk is unavailable, the action proceeds without a journal
entry rather than blocking.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("murmur_ai.agent.action_journal")

JOURNAL_PATH = Path.home() / ".murmur-ai" / "checkpoints" / "action_journal.jsonl"
MAX_BYTES = 256 * 1024
# Records that still need a human decision: dispatched but never settled, or
# settled as uncertain (the action may or may not have taken effect).
UNRESOLVED = {"dispatched", "uncertain"}


class ActionJournal:
    """Append-only JSONL journal with a bounded footprint."""

    def __init__(self, path: Path | str = JOURNAL_PATH, max_bytes: int = MAX_BYTES):
        self.path = Path(path)
        self.max_bytes = max(1024, int(max_bytes))
        self._lock = threading.Lock()
        self._active: dict[str, dict[str, Any]] = {}

    # ---- writing ----

    def _append(self, row: dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > self.max_bytes:
                # Keep one previous generation; the journal is a safety aid,
                # not an audit trail of record (the tool audit log is).
                self.path.replace(self.path.with_suffix(".1.jsonl"))
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:  # pragma: no cover - journaling must never block an action
            logger.debug("Could not write action journal", exc_info=True)

    def begin(
        self,
        *,
        task: str,
        step: int,
        action: str,
        target: str = "",
        observation_id: str = "",
    ) -> str:
        """Record an action *before* it runs; returns its id."""
        entry_id = uuid.uuid4().hex[:12]
        row = {
            "id": entry_id,
            "ts": time.time(),
            "task": " ".join(str(task or "").split())[:160],
            "step": int(step),
            "action": str(action)[:40],
            "target": " ".join(str(target or "").split())[:200],
            "observation_id": str(observation_id)[:40],
            "status": "dispatched",
        }
        with self._lock:
            self._active[entry_id] = row
        self._append(row)
        return entry_id

    def settle(self, entry_id: str, status: str, detail: str = "") -> None:
        """Record the outcome of a previously begun action."""
        with self._lock:
            entry = self._active.pop(entry_id, None)
        row: dict[str, Any] = {
            "id": entry_id,
            "ts": time.time(),
            "status": str(status),
            "detail": " ".join(str(detail or "").split())[:240],
        }
        if entry:
            row.update({
                "task": entry.get("task", ""),
                "step": entry.get("step", 0),
                "action": entry.get("action", ""),
                "target": entry.get("target", ""),
            })
        self._append(row)

    def reconcile(self, entry_id: str, resolution: str = "uncertain_notified") -> None:
        """Mark an unresolved entry as shown to the user so it is not repeated."""
        self.settle(entry_id, resolution)

    # ---- reading ----

    def _rows(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        try:
            for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict) and row.get("id"):
                    rows.append(row)
        except OSError:
            return []
        return rows

    def last_unsettled(self) -> Optional[dict[str, Any]]:
        """Latest entry whose outcome is unknown, or None."""
        open_rows: dict[str, dict[str, Any]] = {}
        for row in self._rows():
            entry_id = str(row["id"])
            status = str(row.get("status", ""))
            if status in UNRESOLVED:
                open_rows[entry_id] = row
            else:
                open_rows.pop(entry_id, None)
        return next(reversed(open_rows.values()), None) if open_rows else None

    @staticmethod
    def describe_unsettled(row: dict[str, Any]) -> str:
        action = str(row.get("action") or "action").lower().replace("_", " ")
        target = str(row.get("target") or "").strip() or "the screen"
        return (
            f"Last time I stopped right after {action} on {target}. "
            "I can't tell whether it worked, so I won't repeat it automatically. "
            "Check the screen and tell me how to continue."
        )


# Module-level singleton shared by the visual loop and tests.
journal = ActionJournal()
