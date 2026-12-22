"""Audit regressions for v1.2.86.

Late steering must not be dropped at the finish line, the action journal must
never persist typed text, and archive recall must survive malformed rows.
"""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from agent.abort import AbortController
from agent.action_journal import ActionJournal
from agent.context_archive import ContextArchive
from agent.loop_detector import LoopDetector
from agent.steering import steering
from agent.task_plan import Subgoal, TaskPlan
from agent.vision_agent import VisionAgent, _action_target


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


def _agent(monkeypatch) -> VisionAgent:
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
    agent.controller = _Controller()
    return agent


def _reply(action: str, **fields) -> dict:
    import json

    return {"message": {"content": json.dumps({"thought": action, "action": action, **fields})}}


def test_late_steering_is_not_dropped_when_a_click_completes_the_plan(monkeypatch):
    agent = _agent(monkeypatch)
    pushed: list[bool] = []
    replies = iter([_reply("CLICK", coordinates=[10, 10]), _reply("CLICK", coordinates=[20, 20])])

    def fake_chat(*args, **kwargs):
        if not pushed:
            pushed.append(True)
            # The person speaks while the final action is being decided.
            steering.push("also save the file")
        return next(replies)

    monkeypatch.setattr(agent, "_chat_with_image", fake_chat)
    plan = TaskPlan(goal="g", subgoals=[Subgoal(0, "only step")])

    result = agent.run_visual_task("g", plan=plan)

    assert "Task finished" in result, result
    assert [subgoal.text for subgoal in plan.subgoals] == ["only step", "also save the file"]
    assert len(agent.controller.actions) == 2


def test_late_steering_is_not_dropped_when_finish_completes_the_plan(monkeypatch):
    agent = _agent(monkeypatch)
    pushed: list[bool] = []
    replies = iter([_reply("FINISH"), _reply("FINISH")])

    def fake_chat(*args, **kwargs):
        if not pushed:
            pushed.append(True)
            steering.push("rename the project")
        return next(replies)

    monkeypatch.setattr(agent, "_chat_with_image", fake_chat)
    plan = TaskPlan(goal="g", subgoals=[Subgoal(0, "only step")])

    result = agent.run_visual_task("g", plan=plan)

    assert "Task finished" in result, result
    assert [subgoal.text for subgoal in plan.subgoals] == ["only step", "rename the project"]


def test_journal_never_persists_typed_text(tmp_path):
    journal = ActionJournal(tmp_path / "journal.jsonl")
    target = _action_target(None, None, "hunter2-secret-password")

    journal.begin(task="task", step=1, action="TYPE", target=target)

    contents = journal.path.read_text(encoding="utf-8")
    assert "hunter2" not in contents
    assert "chars" in target


def test_archive_recall_survives_a_malformed_step(tmp_path):
    archive = ContextArchive(tmp_path / "sessions")
    task = archive.start("goal")
    archive.append({"step": "not-a-number", "result": "corrupt row"}, task)
    archive.append({"step": 3, "action": "TYPE", "result": "typed hello"}, task)

    # A corrupt row must not crash the voice handler, and valid rows survive.
    assert "Step 3" in archive.describe(step=3)
    assert "anything archived" in archive.describe(step=99)
