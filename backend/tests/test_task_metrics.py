"""Task timing metrics: time-to-first-action and actions per minute."""

from __future__ import annotations

from agent.task_metrics import TaskTimer


def test_empty_timer_summary_is_safe():
    summary = TaskTimer().summary()
    assert summary["running"] is False
    assert summary["time_to_first_action_s"] is None
    assert summary["actions_per_min"] == 0.0


def test_first_action_sets_latency_and_counts():
    timer = TaskTimer()
    timer.start()
    timer.mark_step()
    timer.mark_action(at=timer._started_at + 2.0)  # deterministic first action
    timer.mark_action(at=timer._started_at + 4.0)
    timer.mark_step()
    timer.mark_subgoal()

    summary = timer.summary(now=timer._started_at + 6.0)
    assert summary["time_to_first_action_s"] == 2.0
    assert summary["actions"] == 2
    assert summary["steps"] == 2
    assert summary["subgoals_done"] == 1
    assert summary["actions_per_min"] == 20.0  # 2 actions in 6 s


def test_start_resets_previous_numbers():
    timer = TaskTimer()
    timer.start()
    timer.mark_action()
    timer.start()
    summary = timer.summary()
    assert summary["actions"] == 0
    assert summary["time_to_first_action_s"] is None


def test_finish_freezes_elapsed():
    timer = TaskTimer()
    timer.start()
    timer.mark_action()
    timer.finish()
    frozen = timer.summary(now=timer._started_at + 100.0)
    assert frozen["running"] is False
    assert frozen["elapsed_s"] < 100.0
