"""Evidence-gated completion: no plain success claim without support."""

from __future__ import annotations

from agent.evidence import Evidence, EvidenceLedger
from agent.task_plan import Subgoal, TaskPlan
from agent.vision_agent import VisionAgent


def test_ledger_records_and_filters():
    ledger = EvidenceLedger()
    ledger.record(Evidence(0, "first", "obs-1", "deterministic", "ok"))
    ledger.record(Evidence(1, "second", "obs-2", "vlm", "reflected"))
    assert [entry.subgoal for entry in ledger.for_subgoal(0)] == ["first"]
    assert ledger.for_subgoal(2) == []


def test_ledger_is_bounded():
    ledger = EvidenceLedger(max_entries=2)
    for index in range(4):
        ledger.record(Evidence(index, str(index), "", "vlm", ""))
    assert [entry.subgoal_index for entry in ledger.entries] == [2, 3]


def _agent(monkeypatch):
    agent = VisionAgent.__new__(VisionAgent)
    agent.plan = TaskPlan(
        goal="g",
        subgoals=[Subgoal(0, "first"), Subgoal(1, "second")],
    )
    agent.evidence = EvidenceLedger()
    agent._spoken = []
    monkeypatch.setattr(agent, "_speak", agent._spoken.append)
    return agent


def test_missing_evidence_is_not_claimed_as_success(monkeypatch):
    agent = _agent(monkeypatch)
    agent.plan.subgoals[0].done = True
    agent.plan.subgoals[1].done = True
    agent.evidence.record(Evidence(0, "first", "obs", "deterministic", "ok"))

    message = agent._finish_text(3)

    assert "Task finished" not in message
    assert "couldn't verify" in message
    assert "second" in message


def test_vlm_only_evidence_is_reported_as_weak(monkeypatch):
    agent = _agent(monkeypatch)
    for position, subgoal in enumerate(agent.plan.subgoals):
        subgoal.done = True
        agent.evidence.record(Evidence(position, subgoal.text, "obs", "vlm", "reflected"))

    message = agent._finish_text(2)

    assert "Task finished" in message
    assert "confirmed only by the screen model" in message
    assert "All steps are done." in agent._spoken


def test_deterministic_evidence_gives_plain_success(monkeypatch):
    agent = _agent(monkeypatch)
    for position, subgoal in enumerate(agent.plan.subgoals):
        subgoal.done = True
        agent.evidence.record(Evidence(position, subgoal.text, "obs", "deterministic", "changed"))

    assert agent._finish_text(2) == "Task finished after 2 step(s)."
