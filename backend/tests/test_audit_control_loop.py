"""Audit regressions for the control loop.

Covers takeover anchoring on every input path, re-observing after a pause,
guidance-vs-steering routing and the mid-job status index.
"""

from __future__ import annotations

import asyncio
import base64
import io
import threading

import pytest
from PIL import Image

from agent.abort import AbortController
from agent.loop_detector import LoopDetector
from agent.steering import steering
from agent.task_plan import Subgoal, TaskPlan
from agent.vision_agent import ScreenController, VisionAgent


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 180), (20, 30, 50)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def _clean_singleton():
    steering.stop()
    yield
    steering.stop()


class _Controller:
    def __init__(self) -> None:
        self.actions: list[tuple[str, tuple]] = []

    def to_base64(self, raw: bytes) -> str:
        return base64.b64encode(raw).decode("ascii")

    def click(self, *a):
        self.actions.append(("click", a))


def _loop_agent(monkeypatch) -> VisionAgent:
    agent = VisionAgent.__new__(VisionAgent)
    agent.abort = AbortController()
    agent.loop_detector = LoopDetector()
    agent.history = []
    agent.plan = TaskPlan(goal="goal", subgoals=[])
    agent.max_steps = 12
    agent.model = "qwen2.5vl:7b"
    agent._som = False
    agent._app_kb = False
    agent._recovery_attempts = 0
    agent._recovery_hint = ""
    agent._fail_streak = 0
    agent._last_screen_changed = False
    agent.last_capture_detail = "test"
    agent._spoken = []
    monkeypatch.setattr(agent, "_speak", agent._spoken.append)
    monkeypatch.setattr(agent, "_vision_model_available", lambda: (True, ""))
    monkeypatch.setattr(agent, "_capture_for_vlm", lambda: (_png(), 320, 180))
    monkeypatch.setattr(agent, "_verify_post_action", lambda before, action: _png())
    monkeypatch.setattr(agent, "_subgoal_complete", lambda *a, **k: True)
    monkeypatch.setattr(agent, "_app_already_open", lambda _text: False)
    monkeypatch.setattr(agent, "_launch_app_from_subgoal", lambda _text: False)
    monkeypatch.setattr("agent.vision_agent.time.sleep", lambda _seconds: None)
    monkeypatch.setattr("agent.checkpoint.record_progress", lambda *a, **k: None)
    agent.controller = _Controller()
    return agent


# ---------------------------------------------------------------------------
# 1. Every input action must anchor the idle clock
# ---------------------------------------------------------------------------

def test_screen_controller_notes_every_input_action(monkeypatch):
    import agent.vision_agent as va

    notes: list[int] = []
    monkeypatch.setattr("system.user_activity.note_agent_action", lambda: notes.append(1))

    class FakeGui:
        FAILSAFE = True
        PAUSE = 0

        def click(self, *a): pass
        def doubleClick(self, *a): pass
        def rightClick(self, *a): pass
        def moveTo(self, *a): pass
        def dragTo(self, *a): pass
        def scroll(self, *a): pass
        def press(self, *a): pass
        def write(self, *a): pass
        def hotkey(self, *a): pass

    monkeypatch.setattr(va, "pyautogui", FakeGui())
    controller = ScreenController.__new__(ScreenController)
    controller._width = controller._height = 100
    controller._left = controller._top = 0
    controller.monitor = {"left": 0, "top": 0, "width": 100, "height": 100}
    monkeypatch.setattr(ScreenController, "_action_cue", staticmethod(lambda *a: None))
    monkeypatch.setattr(ScreenController, "_cursor_event", staticmethod(lambda *a, **k: None))

    controller.click(10, 10)
    controller.double_click(10, 10)
    controller.type_text("hi")
    controller.press_key("enter")
    controller.hotkey("ctrl", "s")
    controller.scroll("down")

    assert len(notes) == 6


# ---------------------------------------------------------------------------
# 2. A takeover pause must re-observe, never execute the stale decision
# ---------------------------------------------------------------------------

def test_takeover_pause_reobserves_before_acting(monkeypatch):
    agent = _loop_agent(monkeypatch)
    outcomes = iter(["paused", "clear", "clear"])
    monkeypatch.setattr(agent, "_yield_to_user", lambda: next(outcomes))

    replies = iter([
        {"message": {"content": '{"thought":"click one","action":"CLICK","coordinates":[10,10]}'}},
        {"message": {"content": '{"thought":"click one again","action":"CLICK","coordinates":[10,10]}'}},
        {"message": {"content": '{"thought":"done","action":"FINISH"}'}},
    ])
    monkeypatch.setattr(
        agent, "_chat_with_image", lambda *a, **k: next(replies)
    )

    plan = TaskPlan(goal="one step", subgoals=[Subgoal(0, "only step")])
    result = agent.run_visual_task("one step", plan=plan)

    assert "Task finished" in result, result
    # The decision made before the pause was discarded, not executed.
    assert len(agent.controller.actions) == 1


# ---------------------------------------------------------------------------
# 3. A pending guidance question owns the next utterance
# ---------------------------------------------------------------------------

async def _collect(message):
    pass


class _Session:
    def add_turn(self, *args):
        pass

    def uptime(self) -> int:
        return 0


def test_guidance_answer_is_not_swallowed_as_steering(monkeypatch):
    import main

    steering.start("task")
    main.tool_bus._pending.clear()
    main.tool_bus._guidance["guid-1"] = (threading.Event(), {"text": None})
    try:
        handled = asyncio.run(
            main._try_mid_job_intent(_Session(), _collect, "click the file menu")
        )
    finally:
        main.tool_bus._guidance.clear()

    assert handled is False
    assert steering.drain() == []


# ---------------------------------------------------------------------------
# 5. Status index is clamped when step_index is missing
# ---------------------------------------------------------------------------

def test_status_index_is_clamped_when_step_index_missing(monkeypatch):
    import main

    sent: list = []

    async def send(message):
        sent.append(message)

    async def speak(session, send_fn, reply, **kwargs):
        sent.append(reply)

    monkeypatch.setattr(main, "_speak_and_return", speak)
    main.app_state.active_task = {"subgoals": ["first", "second"], "completed": []}
    try:
        handled = asyncio.run(main._try_mid_job_intent(_Session(), send, "status"))
    finally:
        main.app_state.active_task = None

    assert handled is True
    joined = " ".join(
        item if isinstance(item, str) else str(getattr(item, "text", ""))
        for item in sent
    )
    assert "Step 1 of 2" in joined
    assert "first" in joined
