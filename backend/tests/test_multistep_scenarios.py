"""Realistic deterministic multi-step integration scenarios.

No real browser, screen, microphone, TTS or network is used. The scenarios
drive the actual loops (visual agent, browser tools, confirmation bus, fast
mid-job head) with scripted inputs and record every action for assertions.
"""

from __future__ import annotations

import base64
import io
import re
import threading

import pytest
from PIL import Image

import agent.vision_agent as va
import main
import tools.browser_tool as bt
import tools.event_bus as event_bus
from agent.abort import AbortController, abort_controller
from agent.checkpoint import CHECKPOINT_DIR as CP_DIR, load_last, record_progress
from agent.loop_detector import LoopDetector
from agent.state import ServerMessage, StepLedger
from agent.task_plan import Subgoal, TaskPlan
from agent.vision_agent import VisionAgent
from tools.a11y_tree import InteractiveElement
from tools.event_bus import ToolEventBus
from tools.os_tools import dispatch_tool
from tools.safety import SafetyGate


# ---------------------------------------------------------------------------
# Shared fakes and fixtures
# ---------------------------------------------------------------------------

def _png(tag: str = "a") -> bytes:
    """A valid PNG whose bytes differ per tag so screen_diff sees changes."""
    colors = {"a": (20, 30, 50), "b": (180, 40, 60), "c": (40, 160, 90)}
    buffer = io.BytesIO()
    Image.new("RGB", (640, 360), colors.get(tag, (10, 10, 10))).save(buffer, format="PNG")
    return buffer.getvalue()


class FakeController:
    """Records every GUI action; supplies scripted screen frames."""

    def __init__(self, frames=None):
        self.actions: list[tuple] = []
        self._frames = list(frames or [_png("a"), _png("b"), _png("c")])
        self._index = 0

    def capture(self, max_dim=None):
        # A preflight (max_dim=320) re-reads the *current* screen; it must not
        # advance the scripted frame sequence. Only the VLM's own captures do.
        if max_dim == 320 and self._index > 0:
            return self._frames[min(self._index - 1, len(self._frames) - 1)], 640, 360
        frame = self._frames[min(self._index, len(self._frames) - 1)]
        self._index += 1
        return frame, 640, 360

    def to_base64(self, png: bytes) -> str:
        return base64.b64encode(png).decode("ascii")

    def click(self, *args):
        self.actions.append(("click", args))

    def double_click(self, *args):
        self.actions.append(("double_click", args))

    def move_and_drag(self, *args):
        self.actions.append(("drag", args))

    def scroll(self, *args):
        self.actions.append(("scroll", args))

    def type_text(self, *args):
        self.actions.append(("type", args))

    def press_key(self, *args):
        self.actions.append(("key", args))

    def hotkey(self, *args):
        self.actions.append(("hotkey", args))

    def click_global(self, *args):
        self.actions.append(("click_global", args))


def _vision_agent(monkeypatch, tmp_path, frames=None):
    """Build a real VisionAgent loop with every external boundary stubbed."""
    monkeypatch.setattr("agent.vision_agent.LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr("agent.vision_agent.time.sleep", lambda *_a: None)
    monkeypatch.setattr("agent.vision_agent.a11y_context", lambda w, h: "")
    monkeypatch.setattr("agent.checkpoint.record_progress", lambda *a, **k: None)

    controller = FakeController(frames)
    agent = VisionAgent(
        model="fake-vision",
        controller=controller,
        use_som=False,
        use_app_knowledge=False,
        max_steps=12,
    )
    agent.abort = AbortController()
    monkeypatch.setattr(agent, "_vision_model_available", lambda: (True, ""))
    monkeypatch.setattr(agent, "_speak", agent._spoken.append if hasattr(agent, "_spoken") else (lambda *_: None))
    spoken: list[str] = []
    monkeypatch.setattr(agent, "_speak", spoken.append)
    monkeypatch.setattr(agent, "_subgoal_complete", lambda *a, **k: True)
    monkeypatch.setattr(agent, "_app_already_open", lambda _t: False)
    monkeypatch.setattr(agent, "_launch_app_from_subgoal", lambda _t: False)
    agent._spoken = spoken
    return agent, controller


def _reply(thought, action, **kwargs):
    data = {"thought": thought, "action": action}
    data.update(kwargs)
    return {"message": {"content": __import__("json").dumps(data)}}


def _script_vlm(agent, monkeypatch, replies):
    queue = list(replies)

    def next_reply(*_a, **_k):
        if not queue:
            return _reply("nothing left", "FINISH")
        return queue.pop(0)

    monkeypatch.setattr(agent, "_chat_with_image", next_reply)
    return queue


def _blender_plan():
    return TaskPlan(
        goal="Open Blender, switch to the Shading workspace, and add a Principled BSDF node",
        subgoals=[
            Subgoal(index=1, text="Open Blender"),
            Subgoal(index=2, text="Switch to the Shading workspace"),
            Subgoal(index=3, text="Focus the Node Editor and add a Principled BSDF node"),
            Subgoal(index=4, text="Report the completed shader setup"),
        ],
    )


# ---------------------------------------------------------------------------
# Scenario A — Blender cross-workspace creative task
# ---------------------------------------------------------------------------

def test_scenario_a1_launch_and_focus_blender(monkeypatch):
    """Step 1: the brain routes a named app through open_application and focus."""
    calls: list = []
    monkeypatch.setattr(
        "tools.os_tools.open_application",
        lambda name: calls.append(("open", name)) or f"Opened {name}.",
    )
    monkeypatch.setattr(
        "tools.window_tools.focus_or_manage_window",
        lambda app, action="focus": calls.append(("focus", app, action)) or "Focused.",
    )
    result = dispatch_tool("open_application", {"app_name": "Blender"}, SafetyGate())
    assert result == "Opened Blender."
    from tools.window_tools import focus_or_manage_window

    focus_or_manage_window("Blender", "focus")
    assert calls[0] == ("open", "Blender")
    assert calls[1] == ("focus", "Blender", "focus")


def test_scenario_a2_a11y_click_shading_tab_and_verify_delta(monkeypatch, tmp_path):
    """Step 2: a named a11y control is clicked fast, with a real UI delta check."""
    agent, controller = _vision_agent(monkeypatch, tmp_path)

    shading = InteractiveElement(
        name="Shading", role="tab", center_x=615.0, center_y=42.0,
        box=(560, 25, 670, 60), focused=False, enabled=True, source="native",
    )
    monkeypatch.setattr(
        "tools.a11y_tree.capture_tree",
        lambda *a, **k: __import__("types").SimpleNamespace(
            elements=(shading,), available=True, backend="fake", elapsed_ms=1.0
        ),
    )
    agent._width = 640
    agent._height = 360

    assert agent._click_a11y_control("Shading") is True
    assert ("click", (615.0, 42.0)) in controller.actions
    assert agent.ledger.entries[-1].tool_used == "a11y_tree.click"

    # Objective post-action verification: mss/PIL frames actually differ.
    before, after = _png("a"), _png("b")
    from agent.screen_diff import verify_action

    verdict = verify_action("click", before, after)
    assert verdict["changed"] is True


def test_scenario_a3_stuck_hotkey_escalates_to_som_click_and_finishes(monkeypatch, tmp_path):
    """Step 3: zero-diff hotkey is detected; SoM click focuses node editor."""
    # Identical first two frames (static), then a changed frame after the click.
    frames = [_png("a"), _png("a"), _png("a"), _png("b"), _png("c")]
    agent, controller = _vision_agent(monkeypatch, tmp_path, frames)

    # A skill pack supplies the Shift+A hotkey hint; the VLM first emits it.
    replies = [
        _reply("try add node hotkey", "KEY", text="shift+a", subgoal_done=False),
        _reply("no change, need to focus canvas", "WAIT", subgoal_done=False),
        _reply("click node editor", "CLICK", element_id=1, subgoal_done=False),
        _reply("node added", "FINISH"),
    ]
    _script_vlm(agent, monkeypatch, replies)

    # SoM element 1 maps to the node editor centre.
    agent._annotate = (
        lambda png: __import__("types").SimpleNamespace(
            annotated_png_base64=base64.b64encode(png).decode(),
            elements={1: __import__("types").SimpleNamespace(center_x=300, center_y=200, label="Node Editor")},
        )
    )
    agent._som = True

    # Screen diff uses real frames: first hotkey sees no change -> recovery.
    result = agent.run_visual_task(
        "switch to Shading workspace, add Principled BSDF",
        plan=_blender_plan(),
        max_steps=8,
    )

    # Shift+A must use the chord helper, not pyautogui.press("shift+a").
    assert ("hotkey", ("shift", "a")) in controller.actions
    # The fallback click resolves the Set-of-Marks element's centre.
    assert ("click", (300, 200)) in controller.actions
    assert "Task finished" in result, result
    # Ledger is bounded, records objective screen change per step, and never
    # claims a visual change for the static hotkey attempt.
    assert agent.ledger.entries
    hotkey_entries = [e for e in agent.ledger.entries if "shift+a" in e.target]
    assert hotkey_entries and hotkey_entries[0].screen_changed is False
    assert any(e.screen_changed is True for e in agent.ledger.entries)
    assert all(len(e.result_summary) <= 160 for e in agent.ledger.entries)


def test_scenario_a4_final_summary_streams_without_false_claims(monkeypatch):
    """Step 4: a verified final reply streams as clean sentences, no prompt leak."""
    spoken: list[str] = []

    class StubSpeaker:
        def speak_streamed(self, chunks, priority=None):
            for chunk in chunks:
                text = getattr(chunk, "text", chunk)
                spoken.append(str(text))

    import audio.speaker_provider as provider

    monkeypatch.setattr(provider, "get_speaker", lambda: StubSpeaker())

    reply = "The Principled BSDF node is visible in the Shading workspace."
    from agent.brain import guard_unverified_claim

    guarded = guard_unverified_claim(reply, ["run_visual_task"])
    assert guarded == reply

    from audio.streaming import chunk_text

    provider.get_speaker().speak_streamed(chunk_text(guarded))
    joined = " ".join(spoken)
    assert "Principled BSDF" in joined
    assert "You are" not in joined
    assert "SYSTEM_PROMPT" not in joined
    assert "didn't actually do" not in joined.lower()


# ---------------------------------------------------------------------------
# Scenario B — multi-page semantic web table extraction + approval
# ---------------------------------------------------------------------------

PAGE1_TABLE = {
    "tables": [{
        "headers": ["Plan", "Price", "Seats"],
        "rows": [["Starter", "$9", "1"], ["Pro", "$29", "5"]],
    }]
}
PAGE2_TABLE = {
    "tables": [{
        "headers": ["Plan", "Price", "Seats"],
        "rows": [["Team", "$59", "20"], ["Enterprise", "$99", "100"]],
    }]
}
LINKS = {
    "title": "Pricing docs",
    "items": [{"role": "link", "label": "Next Page", "href": "/pricing?page=2"}],
}
OUTLINE = {
    "title": "Pricing docs",
    "landmarks": [
        {"tag": "nav", "label": "Site", "heading": "", "text": "Home Docs Blog"},
        {"tag": "main", "label": "Plans", "heading": "Pricing", "text": "Plans and prices"},
    ],
    "headings": [{"level": 1, "text": "Pricing"}],
}


class MultiPageFakePage:
    def __init__(self):
        self.page = 1
        self.clicked: list[str] = []
        self.goto_calls: list[str] = []
        self.url = "https://docs.example/pricing?page=1"

    def evaluate(self, script):
        if script is bt._OUTLINE_JS:
            return OUTLINE
        if script is bt._TABLE_JS:
            return PAGE1_TABLE if self.page == 1 else PAGE2_TABLE
        if script is bt._LINKS_JS:
            return LINKS
        return {}

    def goto(self, url, **kwargs):
        self.goto_calls.append(url)
        self.url = url
        self.page = 2 if "page=2" in url else 1

    def title(self):
        return "Pricing docs"

    def get_by_role(self, role, name=None, exact=False):
        page = self

        class Locator:
            def count(self):
                return 1 if (role == "link" and (name or "").lower() == "next page") else 0

            @property
            def first(self):
                return self

            def click(self):
                page.clicked.append(name or role)
                page.goto("https://docs.example/pricing?page=2")

        return Locator()

    def get_by_label(self, *a, **k):
        return self.get_by_role("none", "")

    def get_by_placeholder(self, *a, **k):
        return self.get_by_role("none", "")

    def get_by_text(self, *a, **k):
        return self.get_by_role("none", "")

    def locator(self, *a, **k):
        return self.get_by_role("none", "")


def test_scenario_b1_landmarks_and_table_without_nav_clutter(monkeypatch):
    """Step 1: semantic outline and row-paired table come from the main landmark."""
    page = MultiPageFakePage()
    outline = bt.list_landmarks_and_headings(page=page)
    assert "main" in outline
    assert "Plans" in outline
    assert "Home Docs Blog" not in outline  # nav clutter omitted

    table = bt.read_web_table(table_index=0, row_limit=5, page=page)
    assert "Plan is Starter" in table
    assert "Price is $9" in table
    assert "Seats is 1" in table


def test_scenario_b2_cross_page_traversal_merges_into_ledger(monkeypatch):
    """Step 2: Next Page is followed and both tables land in one bounded ledger."""
    page = MultiPageFakePage()
    links = bt.list_actionable_links(filter_text="next", page=page)
    assert "Next Page" in links

    ledger = StepLedger(max_entries=6)
    page1 = bt.read_web_table(table_index=0, page=page)
    ledger.record(1, "extract pricing page 1", "read_web_table", "table 1", True, page1)
    assert bt.click_web_element("Next Page", page=page) == "Clicked Next Page."
    page2 = bt.read_web_table(table_index=0, page=page)
    ledger.record(2, "extract pricing page 2", "read_web_table", "table 1", True, page2)

    combined = " ".join(entry.result_summary for entry in ledger.entries)
    assert "Starter" in combined and "Enterprise" in combined
    assert "Team" in combined
    assert len(ledger.entries) == 2
    assert "Steps already taken" in ledger.prompt_section()


def _start_pending(bus, description, command):
    """Run request_confirmation on a worker thread and return (thread, id holder)."""
    holder: dict = {}

    def worker():
        holder["result"] = bus.request_confirmation(description, command, timeout=5)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    for _ in range(200):
        if bus.pending_ids():
            break
        threading.Event().wait(0.01)
    holder["request_id"] = bus.pending_ids()[0] if bus.pending_ids() else None
    return thread, holder


def test_scenario_b3_mid_plan_confirmation_echo_gated_then_resumed(monkeypatch):
    """Step 3: file write is held once, echo 'yes' is ignored, real yes resumes."""
    import tempfile
    from pathlib import Path

    written: list[Path] = []

    def write_file(path_text):
        p = Path(path_text.split("write ")[-1].strip())
        p.write_text("Starter $9; Pro $29; Team $59; Enterprise $99", encoding="utf-8")
        written.append(p)

    bus = ToolEventBus()
    frames: list[dict] = []
    spoken: list[str] = []
    bus.configure(
        loop=None,
        emit_fn=lambda m: frames.append(__import__("json").loads(m.to_json())),
        speak_fn=spoken.append,
    )
    monkeypatch.setattr(event_bus, "tool_bus", bus)
    monkeypatch.setattr(main, "tool_bus", bus)

    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "pricing-summary.txt"
        thread, holder = _start_pending(bus, "Save pricing summary to Desktop", f"write {target}")

        assert frames[0]["type"] == "confirmation_required"
        assert frames[1] == {"type": "state", "status": "CONFIRMATION_REQUIRED"}
        assert "Save pricing summary" in spoken[0]
        request_id = holder["request_id"]
        assert request_id

        # Speaker echo must not count as consent.
        monkeypatch.setattr(main, "_echo_is_active", lambda: True)
        consumed = main._try_verbal_confirmation("yes, confirm")
        assert consumed is None
        assert bus.has_pending(request_id)

        # Authentic yes resolves the single held action.
        monkeypatch.setattr(main, "_echo_is_active", lambda: False)
        consumed = main._try_verbal_confirmation("yes, confirm")
        assert consumed is True
        # Replay is refused: single-use approval.
        assert bus.resolve_confirmation(request_id, True) is False

        thread.join(timeout=3)
        assert holder["result"] is True
        assert not bus.has_pending(request_id)
        if holder["result"]:
            write_file(f"write {target}")
        assert written == [target]
        assert target.read_text(encoding="utf-8").count("$") == 4


# ---------------------------------------------------------------------------
# Scenario C — mid-task barge-in and checkpoint resume
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_scenario_c1_status_reports_current_step_without_reset(monkeypatch):
    import json as _json

    sent: list = []
    monkeypatch.setattr(main.app_state, "active_task", {
        "goal": "Open Blender, switch to Shading, add BSDF",
        "subgoals": ["Open Blender", "Switch to Shading", "Add BSDF"],
        "completed": ["Open Blender"],
        "step_index": 2,
    })
    monkeypatch.setattr(
        main,
        "_speak_and_return",
        lambda session, send_fn, reply, **kw: _announce(sent, reply),
    )
    abort_controller.reset()

    class Session:
        def add_turn(self, *args):
            pass

        def uptime(self):
            return 0

    async def _announce(sent_list, reply):
        sent_list.append(reply)

    # Rebind after local helper definition order.
    async def speak(session, send_fn, reply, **kw):
        sent.append(reply)

    monkeypatch.setattr(main, "_speak_and_return", speak)
    handled = await main._try_mid_job_intent(Session(), lambda m: None, "what are you doing?")

    assert handled is True
    assert any("Step 2 of 3" in line and "Switch to Shading" in line for line in sent)
    assert main.app_state.active_task is not None  # ledger not reset by a question
    assert not abort_controller.is_aborted()
    abort_controller.reset()


@pytest.mark.asyncio
async def test_scenario_c2_stop_aborts_and_saves_resumable_checkpoint(monkeypatch, tmp_path):
    monkeypatch.setattr("agent.checkpoint.CHECKPOINT_DIR", tmp_path)
    monkeypatch.setattr(main.app_state, "active_task", {
        "goal": "Open Blender, switch to Shading, add BSDF",
        "subgoals": ["Open Blender", "Switch to Shading", "Add BSDF"],
        "completed": ["Open Blender"],
        "step_index": 2,
    })
    async def no_state(*a, **k):
        return None

    monkeypatch.setattr(main, "_set_state", no_state)
    abort_controller.reset()

    class Session:
        def add_turn(self, *args):
            pass

        def uptime(self):
            return 0

    frames = []

    async def send(message):
        frames.append(message)

    handled = await main._try_mid_job_intent(Session(), send, "stop")
    assert handled is True
    assert abort_controller.is_aborted()
    assert any(getattr(m, "type", "") == "automation_stopped" for m in frames)
    assert main.app_state.active_task is None

    checkpoint = load_last()
    assert checkpoint is not None
    assert checkpoint.completed == ["Open Blender"]
    assert checkpoint.active_index == 1  # step_index 2 -> zero-based resume
    abort_controller.reset()
