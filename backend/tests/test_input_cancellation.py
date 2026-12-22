"""Cooperative cancellation for typing and drags.

An abort must stop between chunks, and a cancelled drag must always release
the mouse button so the desktop is never left with a held button.
"""

from __future__ import annotations

from agent.abort import AbortController
from agent.vision_agent import ScreenController, VisionAgent


class _FakeGui:
    def __init__(self):
        self.calls: list[tuple] = []

    def moveTo(self, x, y):
        self.calls.append(("move", x, y))

    def mouseDown(self):
        self.calls.append(("down",))

    def mouseUp(self):
        self.calls.append(("up",))


def _controller(monkeypatch):
    import agent.vision_agent as vision_agent

    gui = _FakeGui()
    monkeypatch.setattr(vision_agent, "pyautogui", gui)
    monkeypatch.setattr(ScreenController, "_action_cue", staticmethod(lambda *a: None))
    monkeypatch.setattr(ScreenController, "_cursor_event", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(ScreenController, "_note_input", staticmethod(lambda: None))
    controller = ScreenController.__new__(ScreenController)
    controller._width = controller._height = 100
    controller._left = controller._top = 0
    controller.monitor = {"left": 0, "top": 0, "width": 100, "height": 100}
    return controller, gui


def test_cancelled_drag_still_releases_the_button(monkeypatch):
    controller, gui = _controller(monkeypatch)
    calls = {"n": 0}

    def cancelled() -> bool:
        calls["n"] += 1
        return calls["n"] > 3

    completed = controller.drag_cancellable(0, 0, 100, 100, cancelled=cancelled, steps=10)

    assert completed is False
    assert ("down",) in gui.calls
    assert gui.calls[-1] == ("up",)
    assert sum(1 for call in gui.calls if call[0] == "up") == 1


class _TypeController:
    def __init__(self):
        self.chunks: list[str] = []
        self.abort: AbortController | None = None

    def type_text(self, text: str) -> None:
        self.chunks.append(text)
        if self.abort is not None:
            self.abort.abort("test")


class _Agent:
    pass


def test_type_is_cancelled_between_chunks():
    agent = _Agent()
    agent.abort = AbortController()
    agent.controller = _TypeController()
    agent.controller.abort = agent.abort
    agent._execute = VisionAgent._execute.__get__(agent, _Agent)

    assert agent._execute("TYPE", None, None, "x" * 60) is True

    # One 24-char chunk went out, then the abort stopped the rest.
    assert len(agent.controller.chunks) == 1
    assert len(agent.controller.chunks[0]) <= 24


class _DragController:
    def __init__(self):
        self.dragged = None

    def drag_cancellable(self, *args, **kwargs):
        self.dragged = (args, kwargs)
        return True


def test_execute_prefers_cancellable_drag():
    agent = _Agent()
    agent.abort = AbortController()
    agent.controller = _DragController()
    agent._execute = VisionAgent._execute.__get__(agent, _Agent)

    assert agent._execute("DRAG", [1, 2], [3, 4], None) is True
    assert agent.controller.dragged is not None
    args, kwargs = agent.controller.dragged
    assert args == (1, 2, 3, 4)
    # Bound methods compare equal for the same function + instance.
    assert kwargs["cancelled"] == agent.abort.is_aborted
