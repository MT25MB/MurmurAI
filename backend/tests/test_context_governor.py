"""Local sliding visual context + latency budget governor tests."""

from __future__ import annotations

import asyncio

from agent.context_governor import (
    ContextGovernor,
    LatencyTracker,
    VisualContextWindow,
)
from agent.state import StepEntry, StepLedger


def test_latency_tracker_median_and_bounds():
    tracker = LatencyTracker(window=3)
    for value in (1.0, 2.0, 9.0, 3.0):
        tracker.record("vlm_step", value)
    assert tracker.median("vlm_step") == 3.0  # last 3: 2,9,3 -> median 3
    tracker.record("vlm_step", -1)
    tracker.record("vlm_step", 9999)
    assert tracker.sample_count() == 3
    assert tracker.median("missing") is None
    summary = tracker.summary()
    assert set(summary) == {
        "stt_s", "llm_step_s", "vlm_step_s", "a11y_s", "tts_first_byte_s"
    }


def test_visual_window_keeps_only_step_n_full_frame():
    window = VisualContextWindow(keep_full=1, keep_crop=1)
    for step in range(1, 6):
        window.add(step, f"frame-{step}", f"crop-{step}")
    current = window.current()
    assert current is not None and current.step == 5
    assert current.b64_png == "frame-5"
    # Step N-1 retains only its diff crop.
    assert window.previous_crop() == "crop-4"
    stats = window.stats()
    assert stats["full_frames"] == 1
    assert stats["diff_crops"] >= 1  # current + previous crop
    assert stats["steps_in_window"] <= 5


def test_compact_history_only_mentions_collapsed_steps():
    window = VisualContextWindow(keep_full=1, keep_crop=1)
    for step in range(1, 6):
        window.add(step, f"frame-{step}")
    ledger = StepLedger()
    for step in range(1, 6):
        ledger.record(step, f"subgoal {step}", "click", "target", True, f"done {step}")
    text = window.compact_history(ledger)
    assert "subgoal 1" in text and "subgoal 2" in text
    assert "subgoal 5" not in text  # current step stays as a full frame


def test_governor_downshifts_scale_and_prefers_a11y_when_slow():
    governor = ContextGovernor(target_step_s=1.0)
    for value in (5.0, 6.0, 7.0):
        governor.step_observe(value)
    assert governor.is_slow() is True
    assert governor.capture_scale(4096) < 4096
    assert governor.capture_scale(4096) >= 320
    assert governor.prefer_a11y(True) is True
    assert governor.prefer_a11y(False) is False

    fast = ContextGovernor(target_step_s=4.0)
    for value in (0.2, 0.3):
        fast.step_observe(value)
    assert fast.is_slow() is False
    assert fast.capture_scale(4096) == 4096


def test_performance_summary_in_health_and_voice(monkeypatch):
    import main
    from agent.context_governor import get_governor

    governor = get_governor()
    governor.latency._samples.clear()
    governor.observe("stt", 0.5)
    governor.observe("llm_step", 1.2)
    governor.observe("vlm_step", 2.3)
    governor.observe("a11y", 0.05)
    governor.observe("tts_first_byte", 0.4)

    response = asyncio.run(main.health())
    import json

    payload = json.loads(response.body)
    assert payload["performance"]["latency"]["stt_s"] == 0.5
    assert payload["performance"]["latency"]["tts_first_byte_s"] == 0.4

    sent = []
    spoken = []

    async def send(message):
        sent.append(message)

    async def speak(session, send_fn, reply, **kwargs):
        spoken.append(reply)

    monkeypatch.setattr(main, "_speak_and_return", speak)

    class Session:
        def add_turn(self, *args):
            pass

    assert asyncio.run(
        main._try_performance_phrase(Session(), send, "how fast are you running?")
    ) is True
    assert "rolling times" in spoken[-1].lower()
    assert "screen reading" in spoken[-1].lower()


def test_brain_chat_records_llm_latency(monkeypatch):
    from agent.brain import Brain

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"message": {"content": "hi"}}

    class FakeClient:
        def post(self, *args, **kwargs):
            return FakeResponse()

    brain = Brain.__new__(Brain)
    brain.local_endpoint = None
    brain._client = FakeClient()
    brain.context_window = 2048
    brain._auto_context = False
    brain.model = "fake"
    from agent.context_governor import get_governor

    before = get_governor().latency.median("llm_step")
    brain._chat([{"role": "user", "content": "hello"}])
    after = get_governor().latency.median("llm_step")
    assert after is not None
    assert before is None or after >= 0
