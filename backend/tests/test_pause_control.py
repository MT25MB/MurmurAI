"""Hands-free pause/resume: reversible control that never beats abort."""

from __future__ import annotations

import asyncio

import pytest

from agent.abort import AbortController
from agent.pause import pause_controller
from agent.steering import steering
from agent.vision_agent import VisionAgent


@pytest.fixture(autouse=True)
def _clean():
    pause_controller.reset()
    steering.stop()
    yield
    pause_controller.reset()
    steering.stop()


def test_pause_controller_roundtrip():
    assert pause_controller.is_paused() is False
    pause_controller.pause()
    assert pause_controller.is_paused() is True
    pause_controller.resume()
    assert pause_controller.is_paused() is False


class _FakeAgent:
    def __init__(self):
        self.abort = AbortController()
        self._spoken: list[str] = []

    def _speak(self, text: str) -> None:
        self._spoken.append(text)


def test_wait_if_paused_blocks_until_resumed(monkeypatch):
    fake = _FakeAgent()
    fake._wait_if_paused = VisionAgent._wait_if_paused.__get__(fake, _FakeAgent)
    pause_controller.pause()
    states = iter([True, True, False])
    monkeypatch.setattr(pause_controller, "is_paused", lambda: next(states, False))
    monkeypatch.setattr(fake.abort, "wait", lambda timeout=None: False)

    assert fake._wait_if_paused() is False
    assert any("Paused" in text for text in fake._spoken)
    assert any("Resuming" in text for text in fake._spoken)


def test_wait_if_paused_yields_to_abort(monkeypatch):
    fake = _FakeAgent()
    fake._wait_if_paused = VisionAgent._wait_if_paused.__get__(fake, _FakeAgent)
    pause_controller.pause()
    monkeypatch.setattr(pause_controller, "is_paused", lambda: True)
    monkeypatch.setattr(fake.abort, "wait", lambda timeout=None: True)

    assert fake._wait_if_paused() is True


async def _collect(message):
    pass


class _Session:
    def uptime(self) -> int:
        return 0


def _run_intent(monkeypatch, text):
    import main

    spoken: list[str] = []

    async def speak(session, send, reply, **kwargs):
        spoken.append(reply)

    monkeypatch.setattr(main, "_speak_and_return", speak)
    handled = asyncio.run(main._try_mid_job_intent(_Session(), _collect, text))
    return handled, spoken


def test_pause_phrase_only_while_a_task_runs(monkeypatch):
    handled, _spoken = _run_intent(monkeypatch, "pause")
    assert handled is False
    assert pause_controller.is_paused() is False

    steering.start("open blender")
    handled, spoken = _run_intent(monkeypatch, "hold on")
    assert handled is True
    assert pause_controller.is_paused() is True
    assert any("Paused" in text for text in spoken)


def test_resume_phrase_clears_the_pause(monkeypatch):
    pause_controller.pause()
    handled, spoken = _run_intent(monkeypatch, "keep going")
    assert handled is True
    assert pause_controller.is_paused() is False
    assert any("Resuming" in text for text in spoken)
