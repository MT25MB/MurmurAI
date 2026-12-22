"""Teaching mode: point at an on-screen control and explain where it is.

The control is resolved from the OS accessibility tree (fast, no VLM), then a
ring annotation is sent to the click-through overlay and a short spoken hint is
given. This never clicks anything: "do it for me" is a separate action.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from agent.state import ServerMessage

logger = logging.getLogger("murmur_ai.agent.guide")


def _default_speak(text: str) -> None:
    try:  # pragma: no cover - TTS optional
        from audio.speaker_provider import get_speaker

        speaker = get_speaker()
        if speaker is not None:
            speaker.speak(text)
    except Exception:  # pragma: no cover - defensive
        logger.debug("Guide speech failed", exc_info=True)


def _default_emit(message: ServerMessage) -> None:
    from tools.event_bus import tool_bus

    tool_bus.emit(message)


def _percent(value: float) -> int:
    """Normalized 0-1000 coordinate as a spoken 0-100 percent."""
    return int(round(max(0.0, min(1000.0, value)) / 10))


def guide_to_control(
    query: str,
    speak: Optional[Callable[[str], None]] = None,
    emit: Optional[Callable[[ServerMessage], None]] = None,
    capture: Optional[Callable] = None,
    screen: Optional[Callable[[], tuple[int, int]]] = None,
) -> str:
    """Resolve a named control, annotate it on screen and say where it is."""
    from tools.a11y_tree import capture_tree, find_control, screen_size

    wanted = " ".join(str(query or "").split())
    if not wanted:
        return "Tell me which control to point at."

    result = (capture or capture_tree)()
    if not result.available or not result.elements:
        message = (
            "I can't read the controls in this session, so I can't point at anything. "
            "Try an interactive desktop session, or ask me to describe the screen instead."
        )
        (speak or _default_speak)(message)
        return message

    control = find_control(result.elements, wanted)
    if control is None:
        message = (
            f"I couldn't find an enabled control named {wanted}. "
            "Try the exact label you see, or ask me to list the controls first."
        )
        (speak or _default_speak)(message)
        return message

    width, height = (screen or screen_size)()
    left = control.box[0] / 1000.0 * width
    top = control.box[1] / 1000.0 * height
    right = control.box[2] / 1000.0 * width
    bottom = control.box[3] / 1000.0 * height
    x = int((left + right) / 2)
    y = int((top + bottom) / 2)
    box_w = max(28, int(right - left))
    box_h = max(28, int(bottom - top))

    message = (
        f"Here it is: {control.name}, the {control.role}. "
        f"About {_percent(control.center_x)} percent from the left and "
        f"{_percent(control.center_y)} percent from the top. I'm circling it on screen."
    )
    (emit or _default_emit)(
        ServerMessage(
            type="annotation",
            kind="ring",
            x=x,
            y=y,
            w=box_w,
            h=box_h,
            text=control.name,
            color="blue",
        )
    )
    (speak or _default_speak)(message)
    return message
