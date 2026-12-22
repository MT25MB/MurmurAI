"""Detect human input so automation yields to the person.

The agent records an anchor (time, OS idle seconds) right after each of its own
actions. New input from the person makes the OS idle time *smaller* than the
anchor predicts, which is exactly a takeover. Platform probes are optional and
best effort: an unavailable probe simply means takeover detection is off.
"""

from __future__ import annotations

import logging
import platform
import shutil
import subprocess
import threading
import time

logger = logging.getLogger("murmur_ai.system.user_activity")

# A quarter second of slack absorbs probe resolution (Windows ticks, xprintidle).
GRACE_S = 0.4

_lock = threading.Lock()
# (monotonic time, idle seconds observed at that moment) after our own action.
_anchor: tuple[float, float] | None = None


def _windows_idle_s() -> float | None:
    try:  # pragma: no cover - platform specific
        import ctypes
        from ctypes import wintypes

        class LastInputInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = LastInputInfo()
        info.cbSize = ctypes.sizeof(LastInputInfo)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        # dwTime is a 32-bit tick count that wraps every ~49 days.
        elapsed_ms = (ctypes.windll.kernel32.GetTickCount64() - info.dwTime) & 0xFFFFFFFF
        return max(0.0, elapsed_ms / 1000.0)
    except Exception:  # pragma: no cover - platform specific
        return None


def _macos_idle_s() -> float | None:
    try:  # pragma: no cover - platform specific
        from Quartz import (  # type: ignore
            CGEventSourceSecondsSinceLastEventType,
            kCGAnyInputEventType,
            kCGEventSourceStateCombinedSessionState,
        )

        return float(
            CGEventSourceSecondsSinceLastEventType(
                kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType
            )
        )
    except Exception:  # pragma: no cover - platform specific
        return None


def _linux_idle_s() -> float | None:
    executable = shutil.which("xprintidle")
    if not executable:
        return None
    try:  # pragma: no cover - platform specific
        output = subprocess.run(
            [executable], capture_output=True, text=True, timeout=2, check=False
        ).stdout.strip()
        return int(output) / 1000.0 if output else None
    except Exception:  # pragma: no cover - platform specific
        return None


def last_user_input_age_s() -> float | None:
    """Seconds since the last keyboard/mouse input, or None when unavailable."""
    system = platform.system()
    if system == "Windows":
        return _windows_idle_s()
    if system == "Darwin":
        return _macos_idle_s()
    if system == "Linux":
        return _linux_idle_s()
    return None


def note_agent_action() -> None:
    """Anchor the idle clock right after one of our own input actions."""
    idle = last_user_input_age_s()
    if idle is None:
        return
    global _anchor
    with _lock:
        _anchor = (time.monotonic(), idle)


def user_took_over(grace_s: float = GRACE_S) -> bool:
    """True when input arrived after our last action, i.e. a person stepped in."""
    idle = last_user_input_age_s()
    if idle is None:
        return False
    with _lock:
        anchor = _anchor
    if anchor is None:
        # Before our first action there is nothing to yield to.
        return False
    anchor_time, anchor_idle = anchor
    expected_idle = anchor_idle + (time.monotonic() - anchor_time)
    return idle < expected_idle - grace_s


def reset() -> None:
    """Forget the anchor (new task, or tests)."""
    global _anchor
    with _lock:
        _anchor = None
