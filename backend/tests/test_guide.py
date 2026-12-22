"""Teaching mode: resolving a control, annotating it and routing the phrase."""

from __future__ import annotations

import asyncio

from agent.guide import guide_to_control
from tools.a11y_tree import AccessibilityResult, InteractiveElement


def _element() -> InteractiveElement:
    return InteractiveElement(
        name="Save",
        role="button",
        center_x=500.0,
        center_y=250.0,
        box=(450.0, 200.0, 550.0, 300.0),
    )


def _result(elements=(), available: bool = True) -> AccessibilityResult:
    return AccessibilityResult(tuple(elements), "test", 1.0, available)


def test_guides_to_a_named_control():
    spoken: list[str] = []
    emitted: list = []

    message = guide_to_control(
        "save",
        speak=spoken.append,
        emit=emitted.append,
        capture=lambda: _result([_element()]),
        screen=lambda: (2000, 1000),
    )

    assert "Save" in message and "button" in message
    ring = emitted[0]
    assert ring.type == "annotation"
    assert ring.kind == "ring"
    # Normalized 0-1000 box mapped onto a 2000x1000 screen.
    assert (ring.x, ring.y) == (1000, 250)
    assert (ring.w, ring.h) == (200, 100)
    assert ring.text == "Save"
    assert spoken == [message]


def test_reports_when_control_is_not_found():
    spoken: list[str] = []
    emitted: list = []

    message = guide_to_control(
        "printer",
        speak=spoken.append,
        emit=emitted.append,
        capture=lambda: _result([_element()]),
        screen=lambda: (1920, 1080),
    )

    assert "couldn't find" in message
    assert emitted == []
    assert spoken == [message]


def test_reports_when_accessibility_is_unavailable():
    spoken: list[str] = []
    emitted: list = []

    message = guide_to_control(
        "save",
        speak=spoken.append,
        emit=emitted.append,
        capture=lambda: _result((), available=False),
        screen=lambda: (1920, 1080),
    )

    assert "can't read the controls" in message
    assert emitted == []


def test_main_routes_guide_phrase(monkeypatch):
    import main
    import agent.guide as guide_module

    monkeypatch.setattr(guide_module, "guide_to_control", lambda query: f"guided {query}")
    sent: list = []

    async def send(message):
        sent.append(message)

    class Session:
        def uptime(self) -> int:
            return 0

    handled = asyncio.run(
        main._try_guide_phrase(Session(), send, "where is the save button?")
    )

    assert handled is True
    assert any("guided save button" in str(getattr(item, "text", "")) for item in sent)


def test_main_ignores_non_guide_text(monkeypatch):
    import main

    async def send(message):
        pass

    class Session:
        pass

    assert asyncio.run(main._try_guide_phrase(Session(), send, "open blender")) is False


def test_main_does_not_guide_vague_pronouns(monkeypatch):
    """'where is it?' has no control name; the brain resolves 'it' from context."""
    import main

    async def send(message):
        pass

    class Session:
        def uptime(self) -> int:
            return 0

    assert asyncio.run(main._try_guide_phrase(Session(), send, "where is it?")) is False
