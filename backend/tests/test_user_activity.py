"""Human-takeover detection: automation yields to real user input."""

from __future__ import annotations

import system.user_activity as activity


def _clock(monkeypatch, start: float = 100.0):
    now = {"t": start}
    monkeypatch.setattr(activity.time, "monotonic", lambda: now["t"])
    return now


def test_no_takeover_before_first_action(monkeypatch):
    _clock(monkeypatch)
    activity.reset()
    monkeypatch.setattr(activity, "last_user_input_age_s", lambda: 0.1)
    assert activity.user_took_over() is False


def test_normal_idle_growth_is_not_takeover(monkeypatch):
    now = _clock(monkeypatch)
    activity.reset()
    idle = {"v": 5.0}
    monkeypatch.setattr(activity, "last_user_input_age_s", lambda: idle["v"])

    activity.note_agent_action()  # anchor at t=100, idle=5
    now["t"] = 101.0
    idle["v"] = 6.0  # exactly what the anchor predicts
    assert activity.user_took_over() is False


def test_new_input_after_action_is_takeover(monkeypatch):
    now = _clock(monkeypatch)
    activity.reset()
    idle = {"v": 5.0}
    monkeypatch.setattr(activity, "last_user_input_age_s", lambda: idle["v"])

    activity.note_agent_action()  # anchor at t=100, idle=5
    now["t"] = 101.0
    idle["v"] = 0.2  # a person just moved the mouse
    assert activity.user_took_over() is True


def test_unavailable_probe_disables_detection(monkeypatch):
    activity.reset()
    monkeypatch.setattr(activity, "last_user_input_age_s", lambda: None)
    activity.note_agent_action()
    assert activity.user_took_over() is False


def test_reset_forgets_the_anchor(monkeypatch):
    now = _clock(monkeypatch)
    activity.reset()
    idle = {"v": 5.0}
    monkeypatch.setattr(activity, "last_user_input_age_s", lambda: idle["v"])

    activity.note_agent_action()
    activity.reset()
    now["t"] = 101.0
    idle["v"] = 0.1
    assert activity.user_took_over() is False
