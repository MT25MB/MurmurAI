"""On-disk archive of compacted task context, pageable by recall.

The context governor keeps only recent frames in memory; older steps collapse
to ledger text. This archive persists that text (never images) per task under
~/.murmur-ai/sessions/<task-id>/context.jsonl, so a long task stays inspectable
and the user can ask "what happened at step 3" without holding anything in RAM.

The archive is bounded, local-only and safe to delete at any time.

All disk operations fail silently: the archive is a recall aid, never a
requirement for acting. If a write or read fails, the agent continues without
the archive entry rather than blocking on disk I/O.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from pathlib import Path

logger = logging.getLogger("murmur_ai.agent.context_archive")

ARCHIVE_ROOT = Path.home() / ".murmur-ai" / "sessions"
MAX_ENTRIES = 500


class ContextArchive:
    """Per-task JSONL archive with bounded retention and paged recall."""

    def __init__(self, root: Path | str = ARCHIVE_ROOT, max_entries: int = MAX_ENTRIES):
        self.root = Path(root)
        self.max_entries = max(50, int(max_entries))
        self._lock = threading.Lock()
        self._task_id = ""

    # ---- writing ----

    def start(self, goal: str) -> str:
        """Begin a new task archive; returns its id (also kept as current)."""
        task_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        with self._lock:
            self._task_id = task_id
        try:
            directory = self.root / task_id
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "goal.txt").write_text(
                " ".join(str(goal or "").split())[:500], encoding="utf-8"
            )
        except OSError:  # pragma: no cover - disk dependent
            logger.debug("Could not create context archive", exc_info=True)
        return task_id

    def current_task(self) -> str:
        with self._lock:
            return self._task_id

    def append(self, entry: dict, task_id: str | None = None) -> None:
        """Append one compact text entry; no-op when no task archive is active."""
        target = task_id or self.current_task()
        if not target:
            return
        row = {"ts": time.time(), **entry}
        path = self.root / target / "context.jsonl"
        try:
            with self._lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._trim(path)
        except OSError:  # pragma: no cover - disk dependent
            logger.debug("Could not append to context archive", exc_info=True)

    def _trim(self, path: Path) -> None:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > self.max_entries:
                path.write_text(
                    "\n".join(lines[-self.max_entries:]) + "\n", encoding="utf-8"
                )
        except OSError:  # pragma: no cover - disk dependent
            pass

    # ---- reading ----

    def latest_task(self) -> str | None:
        """Most recent task id that has an archive, or None."""
        try:
            directories = [
                directory for directory in self.root.iterdir()
                if (directory / "context.jsonl").exists()
            ]
        except OSError:
            return None
        if not directories:
            return None
        return max(directories, key=lambda directory: directory.name).name

    def entries(self, task_id: str | None = None) -> list[dict]:
        target = task_id or self.latest_task()
        if not target:
            return []
        path = self.root / target / "context.jsonl"
        rows: list[dict] = []
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
        except OSError:
            return []
        return rows

    def recall(
        self,
        query: str = "",
        limit: int = 6,
        offset: int = 0,
        task_id: str | None = None,
    ) -> list[dict]:
        """Newest-first page of entries matching a text query."""
        needle = str(query or "").strip().lower()
        rows = self.entries(task_id)
        if needle:
            rows = [
                row for row in rows
                if needle in json.dumps(row, ensure_ascii=False).lower()
            ]
        rows = rows[::-1]  # newest first for paging
        start = max(0, int(offset))
        count = max(1, min(50, int(limit)))
        return rows[start:start + count]

    def describe(self, step: int | None = None, query: str = "", limit: int = 6) -> str:
        """Short spoken summary of archived entries for one step or query."""
        rows = self.entries()
        if step is not None:
            try:
                wanted = int(step)
            except (TypeError, ValueError):
                wanted = -1
            filtered = []
            for row in rows:
                # The archive is a plain file on disk: one malformed row must
                # not crash a voice command.
                try:
                    if int(row.get("step", -1)) == wanted:
                        filtered.append(row)
                except (TypeError, ValueError):
                    continue
            rows = filtered
            subject = f"step {wanted}"
        elif query:
            needle = str(query).lower()
            rows = [
                row for row in rows
                if needle in json.dumps(row, ensure_ascii=False).lower()
            ]
            subject = f"'{query}'"
        else:
            subject = "this task"
        if not rows:
            return f"I don't have anything archived for {subject}."
        lines = []
        for row in rows[-max(1, min(50, limit)):]:
            action = str(row.get("action") or row.get("kind") or "").strip()
            result = str(row.get("result") or row.get("subgoal") or "").strip()
            prefix = f"Step {row['step']}: " if row.get("step") is not None else ""
            line = f"{prefix}{action} {result}".strip()
            if line:
                lines.append(line[:200])
        return f"From the archive for {subject}: " + "; ".join(lines) + "."


# Module-level singleton used by the visual loop and the voice router.
archive = ContextArchive()
