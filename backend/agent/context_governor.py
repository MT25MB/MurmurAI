"""Local context, resolution and latency governor for long GUI workflows.

Everything here is in-process, in-memory telemetry: no data leaves the machine.
The governor does three jobs:

1. Keep a sliding visual window. Only the current step (N) keeps a full frame;
   the previous step (N-1) keeps an optional perceptual-diff crop; older steps
   collapse to one compact ledger line. This holds Ollama KV-cache flat across a
   10+ step workflow.
2. Watch rolling VLM/LLM latency and a11y lookup cost. When step latency exceeds
   the target, capture scale is reduced and the accessibility-tree path is
   preferred over Set-of-Marks grounding.
3. Keep bounded rolling latency samples for STT, model steps, a11y and TTS
   first-byte so "how fast are you running?" and /health can report medians.
"""

from __future__ import annotations

import os
import statistics
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

from agent.task_metrics import TaskTimer

DEFAULT_TARGET_STEP_S = 4.0
DEFAULT_WINDOW = 12
DEFAULT_KEEP_FULL = 1
DEFAULT_KEEP_CROP = 1
MIN_SCALE = 0.5


@dataclass
class PhaseSample:
    kind: str
    seconds: float
    at: float = field(default_factory=time.monotonic)


class LatencyTracker:
    """Thread-safe bounded rolling samples with median reporting."""

    def __init__(self, window: int = DEFAULT_WINDOW) -> None:
        self.window = max(1, int(window))
        self._samples: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def record(self, kind: str, seconds: float) -> None:
        try:
            value = float(seconds)
        except (TypeError, ValueError):
            return
        if value < 0 or value > 3600:
            return
        with self._lock:
            bucket = self._samples.setdefault(str(kind), deque(maxlen=self.window))
            bucket.append(value)

    def median(self, kind: str) -> float | None:
        with self._lock:
            values = list(self._samples.get(str(kind), ()))
        return round(statistics.median(values), 3) if values else None

    def summary(self) -> dict[str, float | None]:
        with self._lock:
            kinds = sorted(self._samples)
        return {
            "stt_s": self.median("stt"),
            "llm_step_s": self.median("llm_step"),
            "vlm_step_s": self.median("vlm_step"),
            "a11y_s": self.median("a11y"),
            "tts_first_byte_s": self.median("tts_first_byte"),
        }

    def sample_count(self) -> int:
        with self._lock:
            return sum(len(bucket) for bucket in self._samples.values())


@dataclass(frozen=True)
class VisualFrame:
    """One step's visual payload with a bounded retention policy."""

    step: int
    b64_png: str
    crop_b64: str | None = None


class VisualContextWindow:
    """Bounded cache of recent frames; old steps collapse to text only."""

    def __init__(
        self,
        keep_full: int = DEFAULT_KEEP_FULL,
        keep_crop: int = DEFAULT_KEEP_CROP,
    ) -> None:
        self.keep_full = max(0, int(keep_full))
        self.keep_crop = max(0, int(keep_crop))
        self._frames: deque[VisualFrame] = deque()

    def add(self, step: int, b64_png: str, crop_b64: str | None = None) -> None:
        self._frames.append(VisualFrame(step, b64_png, crop_b64))
        self.trim()
        # Never hold more than the retention window (full + crop + slack).
        maxlen = self.keep_full + self.keep_crop + 2
        if len(self._frames) > maxlen:
            self._frames = deque(list(self._frames)[-maxlen:])

    def trim(self) -> None:
        """Drop full frames older than the current step minus retention."""
        if not self._frames:
            return
        newest = self._frames[-1].step
        trimmed = []
        for frame in self._frames:
            age = newest - frame.step
            if age < self.keep_full:
                trimmed.append(frame)  # full-resolution frame for current step(s)
            elif age < self.keep_full + self.keep_crop:
                trimmed.append(
                    VisualFrame(
                        step=frame.step,
                        b64_png="",  # old full frame collapsed to text
                        crop_b64=frame.crop_b64,
                    )
                )
            else:
                trimmed.append(VisualFrame(frame.step, "", None))
        self._frames = deque(trimmed)

    def current(self) -> VisualFrame | None:
        return self._frames[-1] if self._frames else None

    def previous_crop(self) -> str | None:
        """Return step N-1's perceptual-diff crop when available."""
        if len(self._frames) < 2:
            return None
        return self._frames[-2].crop_b64

    def compact_history(self, ledger) -> str:
        """Text-only ledger lines for steps already collapsed out of the window."""
        if ledger is None:
            return ""
        current_step = self._frames[-1].step if self._frames else 0
        retained = current_step - self.keep_full - self.keep_crop
        lines = [
            entry.spoken() for entry in getattr(ledger, "entries", ())
            if entry.step_index <= retained
        ]
        return "\n".join(lines)

    def stats(self) -> dict[str, int]:
        full = sum(1 for frame in self._frames if frame.b64_png)
        crops = sum(1 for frame in self._frames if frame.crop_b64)
        return {
            "steps_in_window": len(self._frames),
            "full_frames": full,
            "diff_crops": crops,
        }


class ContextGovernor:
    """Shared per-session governor with resolution and latency decisions."""

    def __init__(self, target_step_s: float | None = None) -> None:
        self.target_step_s = float(
            target_step_s
            if target_step_s is not None
            else os.getenv("MURMUR_STEP_TARGET_S", DEFAULT_TARGET_STEP_S)
        )
        self.latency = LatencyTracker()
        self.visual = VisualContextWindow()
        # Per-task stopwatch: time-to-first-action and actions/minute.
        self.task = TaskTimer()
        self._lock = threading.Lock()

    def observe(self, kind: str, seconds: float) -> None:
        self.latency.record(kind, seconds)

    def step_observe(self, seconds: float, kind: str = "vlm_step") -> None:
        self.observe(kind, seconds)

    def is_slow(self, kind: str = "vlm_step") -> bool:
        median = self.latency.median(kind)
        return median is not None and median > self.target_step_s

    def capture_scale(self, requested: int, model: str = "") -> int:
        """Downshift pixel cap when rolling VLM latency is over target."""
        if not self.is_slow():
            return requested
        scale = max(MIN_SCALE, 1.0 - (self.latency.median("vlm_step") or 0) / (self.target_step_s * 2))
        return max(320, int(requested * scale))

    def prefer_a11y(self, a11y_available: bool) -> bool:
        """Use the fast a11y tree when the VLM is slow and a11y is available."""
        return bool(a11y_available and self.is_slow())

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "target_step_s": self.target_step_s,
                "slow": self.is_slow(),
                "latency": self.latency.summary(),
                "samples": self.latency.sample_count(),
                "visual": self.visual.stats(),
                "task": self.task.summary(),
            }


_governor = ContextGovernor()


def get_governor() -> ContextGovernor:
    return _governor
