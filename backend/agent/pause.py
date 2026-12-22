"""Hands-free pause/resume for long-running automation.

Pause is cooperative and checked between actions (never mid-action), and it is
reversible, unlike abort. Abort always wins over pause. The visual loop owns the
wait; the sidecar router flips the flag when the user says "pause" or "resume".
"""

from __future__ import annotations

import threading


class PauseController:
    """Thread-safe pause flag shared by the voice router and the agent loop."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def pause(self) -> None:
        self._event.set()

    def resume(self) -> None:
        self._event.clear()

    def is_paused(self) -> bool:
        return self._event.is_set()

    def reset(self) -> None:
        """Clear the flag at the start of a new task."""
        self._event.clear()


# Module-level singleton shared by main.py and vision_agent.py.
pause_controller = PauseController()
