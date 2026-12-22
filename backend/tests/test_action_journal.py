"""Write-ahead action journal: unsettled actions are reconciled, never replayed."""

from __future__ import annotations

import json

from agent.action_journal import ActionJournal
from agent.vision_agent import VisionAgent


def test_begin_is_unsettled_until_settled(tmp_path):
    journal = ActionJournal(tmp_path / "journal.jsonl")
    entry = journal.begin(
        task="open blender", step=1, action="CLICK", target="element 3",
        observation_id="obs-1",
    )
    row = journal.last_unsettled()
    assert row is not None
    assert row["id"] == entry
    assert row["action"] == "CLICK"
    assert row["target"] == "element 3"

    journal.settle(entry, "verified", "clicked the menu")
    assert journal.last_unsettled() is None


def test_uncertain_entry_needs_reconciliation(tmp_path):
    journal = ActionJournal(tmp_path / "journal.jsonl")
    entry = journal.begin(task="t", step=2, action="DRAG", target="coordinates 10,20")
    journal.settle(entry, "uncertain", "drag failed halfway")

    row = journal.last_unsettled()
    assert row is not None and row["id"] == entry
    spoken = journal.describe_unsettled(row)
    assert "drag" in spoken.lower()
    assert "won't repeat" in spoken.lower()

    journal.reconcile(entry)
    assert journal.last_unsettled() is None


def test_verified_entries_are_skipped_for_the_latest_unsettled(tmp_path):
    journal = ActionJournal(tmp_path / "journal.jsonl")
    first = journal.begin(task="t", step=1, action="CLICK")
    journal.settle(first, "verified")
    second = journal.begin(task="t", step=2, action="TYPE")
    assert journal.last_unsettled()["id"] == second


def test_journal_is_bounded(tmp_path):
    journal = ActionJournal(tmp_path / "journal.jsonl", max_bytes=1024)
    for index in range(40):
        entry = journal.begin(task="x" * 150, step=index, action="CLICK", target="t" * 150)
        journal.settle(entry, "verified")
    assert journal.path.stat().st_size <= 2048
    assert (tmp_path / "journal.1.jsonl").exists()


def test_next_task_speaks_an_old_unsettled_action(monkeypatch, tmp_path):
    import agent.vision_agent as vision_agent

    journal = ActionJournal(tmp_path / "journal.jsonl")
    journal.path.write_text(
        json.dumps({
            "id": "old-entry",
            "ts": 1.0,  # long ago: treated as a previous session
            "task": "old task",
            "step": 4,
            "action": "CLICK",
            "target": "element 9",
            "status": "dispatched",
        }) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(vision_agent, "journal", journal)

    spoken: list[str] = []

    class FakeAgent:
        pass

    FakeAgent._speak = lambda self, text: spoken.append(text)
    FakeAgent._reconcile_last_action = VisionAgent._reconcile_last_action
    FakeAgent._reconcile_last_action(FakeAgent())

    assert spoken and "click" in spoken[0].lower()
    assert "element 9" in spoken[0]
    # Marked notified so it is not repeated.
    assert journal.last_unsettled() is None
