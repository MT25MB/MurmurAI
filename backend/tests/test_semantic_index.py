"""100%-local semantic index tests: FTS5/BM25, optional vectors, incremental indexing."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

import memory.semantic_index as si
from memory.semantic_index import SearchHit, SemanticIndex
from tools.file_tools import search_my_documents


def _embed_stub(text: str) -> list[float]:
    """Deterministic local embedding: hashed bag of words, no network."""
    buckets = [0.0] * 16
    for word in text.lower().split():
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        buckets[digest[0] % 16] += 1.0
    norm = sum(v * v for v in buckets) ** 0.5 or 1.0
    return [round(v / norm, 6) for v in buckets]


@pytest.fixture
def index(monkeypatch, tmp_path):
    """Index pointed at a temp DB with stubbed local embeddings."""
    idx = SemanticIndex(db_path=tmp_path / "index.db", ollama_host="http://127.0.0.1:9")
    monkeypatch.setattr(idx, "embedding_model", lambda: "embeddinggemma-2")
    monkeypatch.setattr(idx, "_embed", lambda text: _embed_stub(text))
    return idx


@pytest.fixture
def docs(tmp_path):
    folder = tmp_path / "Documents"
    folder.mkdir()
    (folder / "lease.txt").write_text(
        "Residential Lease Agreement\n\n"
        "Subletting: Tenant may not sublet the premises without written consent "
        "of the landlord. Any sublet must be approved 30 days in advance.\n\n"
        "Rent is due on the first of each month.\n",
        encoding="utf-8",
    )
    (folder / "runbook.md").write_text(
        "# API Rotation Runbook\n\n"
        "Rotate the API key every ninety days. Store the new key in the local vault "
        "and revoke the previous token after deployment.\n\n"
        "Escalate to the on-call engineer if rotation fails.\n",
        encoding="utf-8",
    )
    (folder / "notes.pdf").write_bytes(b"not a real pdf")
    return folder


def test_incremental_index_and_hybrid_search(index, docs, monkeypatch):
    monkeypatch.setattr(index, "folders", lambda settings=None: [docs])
    monkeypatch.setattr(
        "tools.file_tools.extract_document",
        lambda path: path.read_text(encoding="utf-8", errors="replace"),
    )

    assert index.index_incremental(max_files=10) == 3  # txt, md and the stub-extractable pdf fixture

    hits = index.search("subletting lease consent", limit=5)
    assert hits
    assert hits[0].source == "hybrid"
    assert "sublet" in hits[0].snippet.lower()
    assert 0.0 <= hits[0].score <= 1.0
    assert hits[0].vector_score >= 0.0

    api_hits = index.search("API key rotation", limit=3)
    assert api_hits
    assert "runbook.md" in api_hits[0].path


def test_incremental_respects_mtime_and_size(index, docs, monkeypatch):
    monkeypatch.setattr(index, "folders", lambda settings=None: [docs])
    monkeypatch.setattr(
        "tools.file_tools.extract_document",
        lambda path: path.read_text(encoding="utf-8", errors="replace"),
    )

    assert index.index_incremental(max_files=10) == 3
    assert index.index_incremental(max_files=10) == 0  # unchanged

    target = docs / "lease.txt"
    target.write_text(target.read_text(encoding="utf-8") + "\nAddendum: pets allowed.\n", encoding="utf-8")
    os.utime(target, None)
    assert index.index_incremental(max_files=10) == 1


def test_pure_bm25_fallback_without_embedding_model(index, docs, monkeypatch):
    monkeypatch.setattr(index, "embedding_model", lambda: None)
    monkeypatch.setattr(index, "_embed", lambda text: None)
    monkeypatch.setattr(index, "folders", lambda settings=None: [docs])
    monkeypatch.setattr(
        "tools.file_tools.extract_document",
        lambda path: path.read_text(encoding="utf-8", errors="replace"),
    )
    index.index_incremental(max_files=10)

    hits = index.search("subletting", limit=3)
    assert hits and hits[0].source == "bm25"
    assert hits[0].vector_score == 0.0


def test_excludes_hidden_and_code_build_dirs(index, tmp_path, monkeypatch):
    root = tmp_path / "scan"
    (root / ".hidden").mkdir(parents=True)
    (root / "node_modules").mkdir()
    (root / "src").mkdir()
    (root / "src" / "notes.txt").write_text("visible note about subletting", encoding="utf-8")
    (root / ".hidden" / "secret.txt").write_text("hidden subletting", encoding="utf-8")
    (root / "node_modules" / "dep.txt").write_text("node subletting", encoding="utf-8")
    monkeypatch.setattr(index, "folders", lambda settings=None: [root])
    monkeypatch.setattr(
        "tools.file_tools.extract_document",
        lambda path: path.read_text(encoding="utf-8", errors="replace"),
    )

    index.index_incremental(max_files=20)
    hits = index.search("subletting", limit=10)
    assert len(hits) == 1
    assert hits[0].path.endswith("notes.txt")


def test_fts5_query_injection_is_data_not_code(index, docs, monkeypatch):
    monkeypatch.setattr(index, "folders", lambda settings=None: [docs])
    monkeypatch.setattr(
        "tools.file_tools.extract_document",
        lambda path: path.read_text(encoding="utf-8", errors="replace"),
    )
    index.index_incremental(max_files=10)
    # FTS5 operators are treated as plain search words, never executed as SQL.
    result = index.search('subletting"; DROP TABLE passages; --')
    assert all("subletting" in hit.snippet.lower() for hit in result)
    assert index.search("subletting")  # table survived the injection attempt
    assert index.search("") == []


def test_voice_tool_returns_top_passage(monkeypatch, index, docs, capsys):
    monkeypatch.setattr("memory.semantic_index.get_index", lambda: index)
    monkeypatch.setattr(index, "folders", lambda settings=None: [docs])
    monkeypatch.setattr(
        "tools.file_tools.extract_document",
        lambda path: path.read_text(encoding="utf-8", errors="replace"),
    )
    result = search_my_documents("what did my lease say about subletting", limit=2)
    assert "sublet" in result.lower()
    assert "lease.txt" in result
    assert "relevance" in result


def test_search_hit_spoken_is_plain():
    hit = SearchHit("a.txt", "a passage", 0.9, -1.0, 0.8, "hybrid")
    spoken = hit.spoken()
    assert "a.txt" in spoken and "a passage" in spoken


def test_stats_reports_counts(index, docs, monkeypatch):
    monkeypatch.setattr(index, "folders", lambda settings=None: [docs])
    monkeypatch.setattr(
        "tools.file_tools.extract_document",
        lambda path: path.read_text(encoding="utf-8", errors="replace"),
    )
    index.index_incremental(max_files=10)
    stats = index.stats()
    assert stats["files"] == 3
    assert stats["passages"] >= 2
    assert stats["embedding_model"] == "embeddinggemma-2"
