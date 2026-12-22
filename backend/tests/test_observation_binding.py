"""Observation-bound actions: preflight refuses stale views.

Every input action is bound to the screen view the model reasoned about. If
the screen, capture area or focused window changed between inference and
execution, the action is refused and a recovery cue is spoken instead.
"""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from agent.abort import AbortController
from agent.loop_detector import LoopDetector
from agent.observation import ObservationRegistry, registry
from agent.task_plan import Subgoal, TaskPlan
from agent.vision_agent import VisionAgent


def _png(color=(20, 30, 50)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 180), color).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def _clear_registry():
    registry.clear()
    yield
    registry.clear()


# ---------------------------------------------------------------------------
# Registry / observation units
# ---------------------------------------------------------------------------

def test_compare_screen_detects_change():
    observation = registry.register(
        monitor={"left": 0, "top": 0, "width": 320, "height": 180},
        png=_png(),
    )
    assert observation.compare_screen(_png()) == (True, "")
    fresh, reason = observation.compare_screen(_png((240, 240, 240)))
    assert fresh is False
    assert "screen changed" in reason


def test_compare_monitor_detects_geometry_change():
    observation = registry.register(
        monitor={"left": 0, "top": 0, "width": 320, "height": 180},
        png=_png(),
    )
    assert observation.compare_monitor(
        {"left": 0, "top": 0, "width": 320, "height": 180}
    ) == (True, "")
    fresh, reason = observation.compare_monitor(
        {"left": -1920, "top": 0, "width": 1920, "height": 1080}
    )
    assert fresh is False
    assert "capture area" in reason


def test_registry_is_bounded():
    small = ObservationRegistry(max_items=3)
    ids = [
        small.register(monitor={"left": 0, "top": 0, "width": 10, "height": 10}, png=_png()).observation_id
        for _ in range(5)
    ]
    assert small.get(ids[0]) is None
    assert small.get(ids[-1]) is not None
    assert small.latest().observation_id == ids[-1]


# ---------------------------------------------------------------------------
# Loop integration
# ---------------------------------------------------------------------------

class _Controller:
    def __init__(self, preflight_png: bytes) -> None:
        self.actions: list[tuple[str, tuple]] = []
        self.preflight_png = preflight_png
        self.monitor = {"left": 0, "top": 0, "width": 320, "height": 180}

    def to_base64(self, raw: bytes) -> str:
        return base64.b64encode(raw).decode("ascii")

    def click(self, *a):
        self.actions.append(("click", a))

    def capture(self, max_dim=None):
        return self.preflight_png, 320, 180


def _agent(monkeypatch, preflight_png: bytes) -> VisionAgent:
    agent = VisionAgent.__new__(VisionAgent)
    agent.abort = AbortController()
    agent.loop_detector = LoopDetector()
    agent.history = []
    agent.plan = TaskPlan(goal="goal", subgoals=[])
    agent.max_steps = 10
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
    agent.controller = _Controller(preflight_png)
    return agent


def _run(agent, replies):
    iterator = iter(replies)
    agent._chat_with_image = lambda *a, **k: next(iterator)
    plan = TaskPlan(goal="one step", subgoals=[Subgoal(0, "only step")])
    return agent.run_visual_task("one step", plan=plan)


def test_fresh_observation_allows_the_action(monkeypatch):
    agent = _agent(monkeypatch, _png())
    result = _run(agent, [
        {"message": {"content": '{"thought":"click","action":"CLICK","coordinates":[10,10]}'}},
        {"message": {"content": '{"thought":"done","action":"FINISH"}'}},
    ])
    assert "Task finished" in result
    assert len(agent.controller.actions) == 1
    import agent.vision_agent as vision_agent

    # The executed action was settled with post-action evidence.
    assert vision_agent.journal.last_unsettled() is None
    # A task archive was opened for later recall.
    assert vision_agent.archive.current_task()


def test_failed_verification_leaves_an_uncertain_journal_entry(monkeypatch):
    agent = _agent(monkeypatch, _png())

    def boom(before, action):
        raise RuntimeError("verification backend failed")

    monkeypatch.setattr(agent, "_verify_post_action", boom)
    result = _run(agent, [
        {"message": {"content": '{"thought":"click","action":"CLICK","coordinates":[10,10]}'}},
    ])
    assert "failed" in result.lower()
    import agent.vision_agent as vision_agent

    row = vision_agent.journal.last_unsettled()
    assert row is not None
    assert row["status"] == "uncertain"


def test_changed_screen_refuses_the_action_and_speaks(monkeypatch):
    agent = _agent(monkeypatch, _png((250, 250, 250)))
    result = _run(agent, [
        {"message": {"content": '{"thought":"click","action":"CLICK","coordinates":[10,10]}'}},
        {"message": {"content": '{"thought":"done","action":"FINISH"}'}},
    ])
    assert "Task finished" in result
    # The stale click never reached the controller.
    assert agent.controller.actions == []
    assert any("didn't click" in text for text in agent._spoken)
    assert any("stale-observation" in record.result for record in agent.history)


def test_focus_change_refuses_the_action(monkeypatch):
    agent = _agent(monkeypatch, _png())
    calls = {"n": 0}

    def title() -> str:
        calls["n"] += 1
        # First read is the observation; the preflight sees a different window.
        return "Blender" if calls["n"] == 1 else "Terminal"

    monkeypatch.setattr("agent.vision_agent._focused_window_title", title)
    result = _run(agent, [
        {"message": {"content": '{"thought":"click","action":"CLICK","coordinates":[10,10]}'}},
        {"message": {"content": '{"thought":"done","action":"FINISH"}'}},
    ])
    assert "Task finished" in result
    assert agent.controller.actions == []
    assert any("focused window changed" in record.result for record in agent.history)


def test_monitor_geometry_change_refuses_the_action(monkeypatch):
    agent = _agent(monkeypatch, _png())
    original_capture = agent.controller.capture

    def capture(max_dim=None):
        agent.controller.monitor = {"left": -1920, "top": 0, "width": 1920, "height": 1080}
        return original_capture(max_dim)

    agent.controller.capture = capture
    result = _run(agent, [
        {"message": {"content": '{"thought":"click","action":"CLICK","coordinates":[10,10]}'}},
        {"message": {"content": '{"thought":"done","action":"FINISH"}'}},
    ])
    assert "Task finished" in result
    assert agent.controller.actions == []
    assert any("capture area changed" in record.result for record in agent.history)
