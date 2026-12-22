"""Context archive: bounded per-task history on disk, paged by recall."""

from __future__ import annotations

import asyncio

from agent.context_archive import ContextArchive


def test_start_append_and_read(tmp_path):
    archive = ContextArchive(tmp_path / "sessions")
    task = archive.start("open blender")
    archive.append({"step": 1, "action": "CLICK", "result": "executed"}, task)
    archive.append({"step": 2, "action": "KEY", "result": "no_change"}, task)

    assert archive.latest_task() == task
    assert (tmp_path / "sessions" / task / "goal.txt").read_text() == "open blender"
    assert [row["step"] for row in archive.entries()] == [1, 2]


def test_recall_pages_newest_first(tmp_path):
    archive = ContextArchive(tmp_path / "sessions")
    task = archive.start("goal")
    for step in range(1, 6):
        archive.append({"step": step, "action": "CLICK", "result": f"r{step}"}, task)

    page = archive.recall(limit=2, offset=1)

    assert [row["step"] for row in page] == [4, 3]


def test_describe_step_and_query(tmp_path):
    archive = ContextArchive(tmp_path / "sessions")
    task = archive.start("goal")
    archive.append({"step": 3, "action": "TYPE", "result": "typed hello"}, task)

    assert "Step 3" in archive.describe(step=3)
    assert "hello" in archive.describe(query="hello")
    assert "anything archived" in archive.describe(step=99)


def test_archive_is_bounded(tmp_path):
    archive = ContextArchive(tmp_path / "sessions", max_entries=60)
    task = archive.start("goal")
    for step in range(80):
        archive.append({"step": step, "result": "x"}, task)

    assert len(archive.entries(task)) == 60
    # The newest entries survive.
    assert archive.entries(task)[-1]["step"] == 79


def test_voice_recall_routes_without_a_model(monkeypatch, tmp_path):
    import main
    import agent.context_archive as context_archive

    archive = context_archive.ContextArchive(tmp_path / "sessions")
    task = archive.start("goal")
    archive.append({"step": 3, "action": "TYPE", "result": "typed hello"}, task)
    monkeypatch.setattr(context_archive, "archive", archive)

    sent: list = []

    async def send(message):
        sent.append(message)

    class Session:
        def uptime(self) -> int:
            return 0

    handled = asyncio.run(
        main._try_archive_phrase(Session(), send, "what happened at step 3")
    )

    assert handled is True
    assert any("Step 3" in str(getattr(item, "text", "")) for item in sent)


def test_voice_recall_ignores_unrelated_text():
    import main

    async def send(message):
        pass

    class Session:
        pass

    assert asyncio.run(main._try_archive_phrase(Session(), send, "open blender")) is False
