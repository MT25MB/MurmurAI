"""Observation-bound actions: refuse to act on a stale view of the screen.

Every capture the agent reasons about is registered as an Observation with an
identity (preflight frame, monitor geometry, focused window) and the
Set-of-Marks element map it produced. Immediately before any input action the
agent re-checks that binding. If the window moved, a dialog closed, focus
changed or the target control is gone, the action is refused and a spoken
recovery cue is emitted instead of clicking somewhere unintended.

This mirrors NOCA's ``state_id`` / resource-epoch preflight: a model proposal is
only valid against the exact observation it saw. Everything is local and
in-memory; observations are bounded and never written to disk.
"""

from __future__ import annotations

import io
import itertools
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Optional

from agent.loop_detector import screen_hash
from agent.screen_diff import ScreenVerdict, diff_screens

logger = logging.getLogger("murmur_ai.agent.observation")

MAX_OBSERVATIONS = 12
# A control that moved more than this fraction of the screen is not the same
# target any more (normalized 0-1000 units, so 60 is 6%).
ELEMENT_MOVE_TOLERANCE = 60.0


@dataclass(frozen=True)
class ObservedElement:
    """One marked UI element bound to the observation that produced it."""

    element_id: int
    label: str
    role: str
    box: tuple[float, float, float, float]  # normalized 0-1000 (x1, y1, x2, y2)
    center_x: float
    center_y: float


@dataclass
class Observation:
    """A single screen view the agent may act on, with its identity."""

    observation_id: str
    created_at: float
    monitor: dict[str, int]
    focused_title: str
    screen_hash: Optional[int]
    preflight_png: bytes
    elements: dict[int, ObservedElement] = field(default_factory=dict)

    def element(self, element_id: Optional[int]) -> Optional[ObservedElement]:
        if element_id is None:
            return None
        return self.elements.get(int(element_id))

    def compare_screen(self, current_png: bytes) -> tuple[bool, str]:
        """True when the current frame still matches the observed one."""
        verdict = diff_screens(self.preflight_png, current_png)
        if verdict == ScreenVerdict.ERROR:
            return False, "I couldn't re-read the screen"
        if verdict == ScreenVerdict.CHANGED:
            return False, "the screen changed"
        return True, ""

    def compare_monitor(self, monitor: dict[str, int]) -> tuple[bool, str]:
        """True when the capture area (multi-monitor geometry) is unchanged."""
        current = monitor or {}
        # A shared default keeps "unknown" (empty) consistent on both sides:
        # no geometry recorded and none available is not a change.
        for key in ("left", "top", "width", "height"):
            if int(current.get(key, 0)) != int(self.monitor.get(key, 0)):
                return False, "the capture area changed"
        return True, ""


def _preflight_frame(png_bytes: bytes, max_dim: int = 320) -> bytes:
    """Small PNG kept for the preflight diff (bounded memory per observation).

    If PIL is unavailable or the capture is corrupt, fall back to the original
    bytes. The screen diff still works on the full-size frame; it just uses more
    memory. This must never block an action — the observation remains valid.
    """
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        image.thumbnail((max_dim, max_dim))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()
    except Exception:  # pragma: no cover - corrupt capture
        logger.debug("Preflight frame conversion failed; using full-size frame", exc_info=True)
        return png_bytes


class ObservationRegistry:
    """Bounded, thread-safe store of recent observations keyed by id."""

    def __init__(self, max_items: int = MAX_OBSERVATIONS) -> None:
        self._lock = threading.Lock()
        self._items: OrderedDict[str, Observation] = OrderedDict()
        self._counter = itertools.count(1)
        self._max = max(1, int(max_items))

    def register(
        self,
        *,
        monitor: dict[str, int],
        png: bytes,
        focused_title: str = "",
        elements: Optional[dict[int, ObservedElement]] = None,
    ) -> Observation:
        digest = screen_hash(png)
        observation = Observation(
            observation_id=(
                f"obs-{next(self._counter)}-"
                f"{(digest & 0xFFFF) if digest is not None else 0:04x}"
            ),
            created_at=time.time(),
            monitor={key: int(value) for key, value in (monitor or {}).items()},
            focused_title=str(focused_title or ""),
            screen_hash=digest,
            preflight_png=_preflight_frame(png),
            elements=dict(elements or {}),
        )
        with self._lock:
            self._items[observation.observation_id] = observation
            while len(self._items) > self._max:
                self._items.popitem(last=False)
        return observation

    def get(self, observation_id: str) -> Optional[Observation]:
        with self._lock:
            return self._items.get(str(observation_id))

    def latest(self) -> Optional[Observation]:
        with self._lock:
            return next(reversed(self._items.values()), None)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


# Module-level singleton shared by the visual loop and tests.
registry = ObservationRegistry()
