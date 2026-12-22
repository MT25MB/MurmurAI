"""Per-task timing metrics for the agent loops.

Bounded, in-memory only: /health and "how fast are you running?" use it to
report time-to-first-action and actions per minute. Nothing is persisted and
nothing leaves the machine.
"""

from __future__ import annotations

import threading
import time
from typing import Optional


class TaskTimer:
    """Thread-safe stopwatch for one agent task (start, milestones, summary)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at: Optional[float] = None
        self._finished_at: Optional[float] = None
        self._first_action_at: Optional[float] = None
        self._actions = 0
        self._steps = 0
        self._subgoals = 0

    def start(self) -> None:
        """Begin a new task, discarding the previous task's numbers."""
        with self._lock:
            self._started_at = time.monotonic()
            self._finished_at = None
            self._first_action_at = None
            self._actions = 0
            self._steps = 0
            self._subgoals = 0

    def finish(self) -> None:
        """Stop the clock but keep the numbers available for reporting."""
        with self._lock:
            if self._started_at is not None and self._finished_at is None:
                self._finished_at = time.monotonic()

    def mark_step(self) -> None:
        with self._lock:
            self._steps += 1

    def mark_action(self, at: Optional[float] = None) -> None:
        """Record one executed GUI action; the first one sets the latency mark."""
        with self._lock:
            if self._started_at is None:
                self._started_at = time.monotonic()
            self._actions += 1
            if self._first_action_at is None:
                self._first_action_at = at if at is not None else time.monotonic()

    def mark_subgoal(self) -> None:
        with self._lock:
            self._subgoals += 1

    def summary(self, now: Optional[float] = None) -> dict:
        """Bounded JSON-safe metrics for /health and spoken status."""
        with self._lock:
            started = self._started_at
            first = self._first_action_at
            actions = self._actions
            steps = self._steps
            subgoals = self._subgoals
            ended = self._finished_at
        if started is None:
            return {
                "running": False,
                "elapsed_s": 0.0,
                "time_to_first_action_s": None,
                "actions_per_min": 0.0,
                "actions": 0,
                "steps": 0,
                "subgoals_done": 0,
            }
        elapsed = max(0.0, (ended if ended is not None else (now or time.monotonic())) - started)
        return {
            "running": ended is None,
            "elapsed_s": round(elapsed, 2),
            "time_to_first_action_s": round(first - started, 3) if first is not None else None,
            "actions_per_min": round(actions / elapsed * 60, 2) if elapsed > 0 and actions else 0.0,
            "actions": actions,
            "steps": steps,
            "subgoals_done": subgoals,
        }
