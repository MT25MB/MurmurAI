"""Mid-task steering: instructions spoken while a visual task is running.

The visual loop owns a queue while it works. A new utterance that is not a
stop, a status question, a yes/no confirmation or a screen question is folded
into the running plan instead of spawning a competing brain turn.
"""

from __future__ import annotations

import threading
from collections import deque


class SteeringQueue:
    """Thread-safe, bounded queue of user updates for the active task."""

    def __init__(self, max_items: int = 8) -> None:
        self._lock = threading.Lock()
        self._items: deque[str] = deque(maxlen=max_items)
        self._active = False
        self._owner = ""

    def start(self, owner: str = "") -> None:
        """Mark a task as running and clear any stale instructions."""
        with self._lock:
            self._active = True
            self._owner = " ".join(str(owner or "").split())[:160]
            self._items.clear()

    def stop(self) -> None:
        with self._lock:
            self._active = False
            self._owner = ""
            self._items.clear()

    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def owner(self) -> str:
        with self._lock:
            return self._owner

    def push(self, text: str) -> bool:
        """Queue one instruction. Returns False when no task is running."""
        clean = " ".join(str(text or "").split())[:300]
        if not clean:
            return False
        with self._lock:
            if not self._active:
                return False
            self._items.append(clean)
            return True

    def drain(self) -> list[str]:
        """Return and clear every queued instruction (oldest first)."""
        with self._lock:
            items = list(self._items)
            self._items.clear()
            return items

    def pending(self) -> int:
        with self._lock:
            return len(self._items)


# Module-level singleton shared by the visual loop and the sidecar router.
steering = SteeringQueue()
