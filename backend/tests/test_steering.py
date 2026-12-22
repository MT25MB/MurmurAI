"""Mid-task steering: queue semantics, plan merge and voice routing."""

from __future__ import annotations

import asyncio
import base64
import io

import pytest
from PIL import Image

from agent.abort import AbortController
from agent.loop_detector import LoopDetector
from agent.steering import SteeringQueue, steering
from agent.task_plan import Subgoal, TaskPlan
from agent.vision_agent import VisionAgent


@pytest.fixture(autouse=True)
def _clean_singleton():
    steering.stop()
    yield
    steering.stop()


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 180), (20, 30, 50)).save(buffer, format="PNG")
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Queue semantics
# ---------------------------------------------------------------------------

def test_push_requires_an_active_task():
    queue = SteeringQueue()
    assert queue.push("do this") is False
    queue.start("open blender")
    assert queue.push("do this") is True
    assert queue.is_active() is True


def test_drain_returns_and_clears_in_order():
    queue = SteeringQueue()
    queue.start()
    queue.push("first")
    queue.push("second")
    assert queue.drain() == ["first", "second"]
    assert queue.drain() == []


def test_stop_clears_queue_and_owner():
    queue = SteeringQueue()
    queue.start("goal")
    queue.push("update")
    queue.stop()
    assert queue.is_active() is False
    assert queue.owner() == ""
    assert queue.pending() == 0


def test_queue_is_bounded():
    queue = SteeringQueue(max_items=3)
    queue.start()
    for index in range(5):
        queue.push(f"update {index}")
    items = queue.drain()
    assert len(items) == 3
    assert items[-1] == "update 4"


# ---------------------------------------------------------------------------
# Plan merge
# ---------------------------------------------------------------------------

def test_apply_steering_appends_subgoal_and_sets_hint(monkeypatch):
    class Fake:
        plan = TaskPlan(goal="g", subgoals=[Subgoal(0, "first")])
        _recovery_hint = ""
        _speak = staticmethod(lambda _text: None)

    Fake._apply_steering = VisionAgent._apply_steering
    fake = Fake()
    fake._apply_steering(["no, use the menu instead"])

    assert [s.text for s in fake.plan.subgoals] == ["first", "no, use the menu instead"]
    assert "USER UPDATE" in fake._recovery_hint
    assert "no, use the menu instead" in fake._recovery_hint


# ---------------------------------------------------------------------------
# Loop integration: a mid-run instruction is folded into the plan
# ---------------------------------------------------------------------------

def _loop_agent(monkeypatch):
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
    monkeypatch.setattr("system.user_activity.user_took_over", lambda *a, **k: False)

    class Controller:
        def to_base64(self, raw: bytes) -> str:
            return base64.b64encode(raw).decode("ascii")

        def click(self, *a):
            pass

    agent.controller = Controller()
    return agent


def test_steering_update_is_folded_into_running_plan(monkeypatch):
    agent = _loop_agent(monkeypatch)
    pushed: list[bool] = []
    replies = iter([
        {"message": {"content": '{"thought":"click one","action":"CLICK","coordinates":[10,10]}'}},
        {"message": {"content": '{"thought":"click two","action":"CLICK","coordinates":[20,20]}'}},
        {"message": {"content": '{"thought":"done","action":"FINISH"}'}},
    ])

    def fake_chat(system, prompt, image, format_json=False):
        if not pushed:
            pushed.append(True)
            # Simulates the person speaking while the first action runs.
            steering.push("use the menu instead")
        return next(replies)

    monkeypatch.setattr(agent, "_chat_with_image", fake_chat)

    plan = TaskPlan(
        goal="two steps",
        subgoals=[Subgoal(0, "first step"), Subgoal(1, "second step")],
    )
    result = agent.run_visual_task("two steps", plan=plan)

    assert "Task finished" in result, result
    assert [s.text for s in plan.subgoals][:2] == ["first step", "second step"]
    assert "use the menu instead" in [s.text for s in plan.subgoals]
    # The queue is always released when the task ends.
    assert steering.is_active() is False
    # Completed steps are archived for later recall.
    import agent.vision_agent as vision_agent

    assert vision_agent.archive.entries()


# ---------------------------------------------------------------------------
# Voice routing
# ---------------------------------------------------------------------------

def _run(coroutine):
    return asyncio.run(coroutine)


def test_mid_job_routes_chat_to_steering(monkeypatch):
    import main

    sent = []

    async def send(message):
        sent.append(message)

    async def speak(session, send_fn, reply, **kwargs):
        sent.append(reply)

    monkeypatch.setattr(main, "_speak_and_return", speak)
    main.tool_bus._pending.clear()
    main.app_state.pending_update = None
    steering.start("open blender")

    class Session:
        def add_turn(self, *args):
            pass

    handled = _run(main._try_mid_job_intent(Session(), send, "actually use the menu"))

    assert handled is True
    assert steering.drain() == ["actually use the menu"]


def test_mid_job_does_not_swallow_confirmation(monkeypatch):
    import main

    async def send(message):
        pass

    main.tool_bus._pending.clear()
    main.tool_bus._pending["held"] = (__import__("threading").Event(), {"approved": False})
    steering.start("open blender")
    try:
        handled = _run(main._try_mid_job_intent(object(), send, "yes"))
    finally:
        main.tool_bus._pending.clear()
    assert handled is False
    assert steering.drain() == []


def test_mid_job_status_reports_steering_owner(monkeypatch):
    import main

    sent = []

    async def send(message):
        sent.append(message)

    async def speak(session, send_fn, reply, **kwargs):
        sent.append(reply)

    monkeypatch.setattr(main, "_speak_and_return", speak)
    main.app_state.active_task = None
    steering.start("organize my downloads")

    class Session:
        def add_turn(self, *args):
            pass

    assert _run(main._try_mid_job_intent(Session(), send, "what are you doing?")) is True
    assert any("organize my downloads" in str(item) for item in sent)
