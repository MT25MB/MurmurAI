"""100% local hybrid semantic index for the user's opted-in documents.

A small SQLite database with an FTS5 (BM25) table lives at
``~/.murmur-ai/index.db``. When a local Ollama embedding model is available its
vectors are stored beside the lexical index and blended into search scores;
when no model is pulled, search degrades gracefully to pure BM25. Nothing is
ever sent to a cloud service and no new dependency is required.

Indexing is incremental: a file is re-read only when its ``mtime_ns`` or size
changes, and hidden/system/build directories are skipped. The indexer exposes a
bounded ``index_incremental`` step so it can be run from a low-priority periodic
task without holding the UI thread.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

INDEX_PATH = Path.home() / ".murmur-ai" / "index.db"

DEFAULT_FOLDERS: tuple[str, ...] = ("~/Documents", "~/Desktop")
DEFAULT_EXCLUDE_DIRS = frozenset({
    "node_modules", ".git", ".venv", "venv", "__pycache__", ".idea", ".vscode",
    "dist", "build", "target", "site-packages", "AppData", "Library", ".cache",
    ".npm", ".cargo", ".rustup", ".Trash", ".murmur-ai",
})
SUPPORTED_SUFFIXES = frozenset({".txt", ".md", ".markdown", ".pdf", ".docx"})
EMBEDDING_MODELS: tuple[str, ...] = (
    "embeddinggemma-2", "nomic-embed-text", "all-minilm",
)

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_PASSAGE_CHARS = 1200
MAX_PASSAGES_PER_FILE = 400


@dataclass(frozen=True)
class SearchHit:
    """One passage-level match returned to the voice tool."""

    path: str
    snippet: str
    score: float
    bm25_score: float
    vector_score: float
    source: str  # "hybrid" | "bm25"

    def spoken(self) -> str:
        return (
            f"{self.path}. {self.snippet} "
            f"(relevance {self.score:.2f}, {self.source})."
        )


def _expand(path_text: str) -> Path:
    return Path(os.path.expanduser(path_text or "")).resolve()


def _is_hidden_or_excluded(path: Path, exclude: frozenset[str]) -> bool:
    for part in path.parts:
        if part.startswith(".") or part in exclude:
            return True
    return False


def _split_passages(text: str) -> list[str]:
    """Split cleaned document text into bounded, overlapping-free passages."""
    blocks = [block.strip() for block in text.split("\n\n") if block.strip()]
    passages: list[str] = []
    for block in blocks:
        if len(block) <= MAX_PASSAGE_CHARS:
            passages.append(block)
            continue
        words = block.split()
        current: list[str] = []
        size = 0
        for word in words:
            if size + len(word) + 1 > MAX_PASSAGE_CHARS and current:
                passages.append(" ".join(current))
                current, size = [], 0
            current.append(word)
            size += len(word) + 1
        if current:
            passages.append(" ".join(current))
    return passages[:MAX_PASSAGES_PER_FILE]


class SemanticIndex:
    """SQLite + FTS5 index with optional local vector embeddings."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        ollama_host: str | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path else INDEX_PATH
        self.ollama_host = (ollama_host or os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")).rstrip("/")
        self._embedding_model: str | None | bool = None  # None = unprobed
        self._init_db()

    # ---- schema ----

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS files (
                    path TEXT PRIMARY KEY,
                    mtime_ns INTEGER NOT NULL,
                    size INTEGER NOT NULL,
                    indexed_at REAL NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
                    path UNINDEXED, text, tokenize='unicode61'
                );
                CREATE TABLE IF NOT EXISTS vectors (
                    path TEXT NOT NULL,
                    passage_no INTEGER NOT NULL,
                    model TEXT NOT NULL,
                    vector TEXT NOT NULL,
                    PRIMARY KEY (path, passage_no)
                );
                """
            )

    # ---- embedding model (optional) ----

    def embedding_model(self) -> str | None:
        """Return a pulled local embedding model name, or None when absent."""
        if self._embedding_model is not None:
            return self._embedding_model or None
        try:
            import httpx

            response = httpx.get(f"{self.ollama_host}/api/tags", timeout=2.0)
            response.raise_for_status()
            names = {
                str(m.get("name", "")).split(":")[0]
                for m in (response.json().get("models") or [])
                if isinstance(m, dict)
            }
            for candidate in EMBEDDING_MODELS:
                if candidate in names:
                    self._embedding_model = candidate
                    return candidate
        except Exception:
            logger_debug("Ollama embedding probe unavailable")
        self._embedding_model = False
        return None

    def _embed(self, text: str) -> Optional[list[float]]:
        model = self.embedding_model()
        if not model:
            return None
        try:
            import httpx

            response = httpx.post(
                f"{self.ollama_host}/api/embeddings",
                json={"model": model, "prompt": text[:2000]},
                timeout=10.0,
            )
            response.raise_for_status()
            vector = (response.json() or {}).get("embedding")
            if isinstance(vector, list) and vector:
                return [float(v) for v in vector]
        except Exception:
            logger_debug("Embedding request failed")
        return None

    # ---- indexing ----

    def folders(self, settings: Optional[dict[str, Any]] = None) -> list[Path]:
        """Opted-in folders: settings override, else Documents + Desktop."""
        configured: Sequence[str] | None = None
        if settings and isinstance(settings.get("index_folders"), list):
            configured = [str(value) for value in settings["index_folders"]]
        if configured is None:
            try:
                from system.settings_tools import load_settings

                value = load_settings().get("index_folders")
                if isinstance(value, list):
                    configured = [str(entry) for entry in value]
            except Exception:
                logger_debug("Could not read index folders setting")
        raw = list(configured or DEFAULT_FOLDERS)
        return [_expand(item) for item in raw]

    def _needs_index(self, conn: sqlite3.Connection, path: Path, stat: os.stat_result) -> bool:
        row = conn.execute(
            "SELECT mtime_ns, size FROM files WHERE path = ?", (str(path),)
        ).fetchone()
        return row is None or row["mtime_ns"] != stat.st_mtime_ns or row["size"] != stat.st_size

    def index_incremental(
        self,
        folders: Optional[Iterable[Path | str]] = None,
        max_files: int = 40,
        extractor=None,
        settings: Optional[dict[str, Any]] = None,
    ) -> int:
        """Index changed files up to ``max_files``; return files reindexed.

        ``extractor`` is injectable for deterministic tests and defaults to
        ``tools.file_tools.extract_document``.
        """
        if extractor is None:
            from tools.file_tools import extract_document as extractor

        roots = list(folders) if folders is not None else self.folders(settings)
        exclude = DEFAULT_EXCLUDE_DIRS
        processed = 0
        with self._connect() as conn:
            for root in roots:
                root = _expand(str(root))
                if not root.is_dir():
                    continue
                for dirpath, dirnames, filenames in os.walk(root, topdown=True):
                    # Exclusions apply below the opted-in root, never to the
                    # user's parent directories (which may be AppData/temp).
                    dirnames[:] = [
                        d for d in dirnames
                        if not d.startswith(".") and d not in exclude
                    ]
                    relative = Path(dirpath).relative_to(root)
                    if any(part in exclude or part.startswith(".") for part in relative.parts):
                        continue
                    for name in filenames:
                        if processed >= max_files:
                            return processed
                        path = Path(dirpath) / name
                        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
                            continue
                        try:
                            stat = path.stat()
                            if stat.st_size > MAX_FILE_BYTES or not self._needs_index(conn, path, stat):
                                continue
                            text = str(extractor(path) or "").strip()
                            if not text:
                                continue
                            self._store_document(conn, path, stat, text)
                            processed += 1
                        except (OSError, ValueError):
                            continue
            return processed

    def _store_document(
        self,
        conn: sqlite3.Connection,
        path: Path,
        stat: os.stat_result,
        text: str,
    ) -> None:
        path_text = str(path)
        conn.execute("DELETE FROM passages WHERE path = ?", (path_text,))
        conn.execute("DELETE FROM vectors WHERE path = ?", (path_text,))
        for index, passage in enumerate(_split_passages(text)):
            conn.execute(
                "INSERT INTO passages(path, text) VALUES (?, ?)", (path_text, passage)
            )
            vector = self._embed(passage)
            if vector:
                conn.execute(
                    "INSERT INTO vectors(path, passage_no, model, vector) VALUES (?, ?, ?, ?)",
                    (path_text, index, self.embedding_model(), json.dumps(vector)),
                )
        conn.execute(
            "INSERT OR REPLACE INTO files(path, mtime_ns, size, indexed_at) VALUES (?, ?, ?, ?)",
            (path_text, stat.st_mtime_ns, stat.st_size, time.time()),
        )

    # ---- search ----

    @staticmethod
    def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
        if not left or not right or len(left) != len(right):
            return 0.0
        dot = sum(a * b for a, b in zip(left, right))
        norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
        return dot / norm if norm else 0.0

    @staticmethod
    def _fts_query(query: str) -> str:
        """Turn plain speech into a safe FTS5 OR query (data, never SQL)."""
        import re

        words = [word for word in re.findall(r"\w+", query or "") if len(word) > 1]
        if not words:
            return ""
        # Double-quote tokens so punctuation and operators cannot change syntax.
        return " OR ".join('"' + word.replace('"', '""') + '"' for word in words[:24])

    def search(self, query: str, limit: int = 5) -> list[SearchHit]:
        """Hybrid passage search; pure BM25 when no embedding model exists."""
        fts_query = self._fts_query(query)
        if not fts_query:
            return []
        limit = max(1, min(int(limit or 5), 20))
        with self._connect() as conn:
            try:
                rows = conn.execute(
                    "SELECT path, text, bm25(passages) AS score "
                    "FROM passages WHERE passages MATCH ? ORDER BY score LIMIT ?",
                    (fts_query, limit * 8),
                ).fetchall()
            except sqlite3.OperationalError:
                logger_debug("Invalid FTS query ignored")
                return []
        if not rows:
            return []

        query_vector = self._embed((query or "").strip())
        hits: list[SearchHit] = []
        best_bm25 = min(float(row["score"]) for row in rows)  # FTS5 BM25 is negative (lower is better)
        span = max(abs(best_bm25), 1e-6)
        for row in rows:
            bm25 = float(row["score"])
            lexical = min(1.0, max(0.0, 1.0 - abs(bm25) / span))
            vector_score = 0.0
            if query_vector:
                vector_row = conn.execute(
                    "SELECT vector FROM vectors WHERE path = ? ORDER BY passage_no LIMIT 1",
                    (row["path"],),
                ).fetchone()
                if vector_row:
                    try:
                        stored = json.loads(vector_row["vector"])
                        vector_score = self._cosine(query_vector, stored)
                    except Exception:
                        vector_score = 0.0
            score = 0.65 * lexical + 0.35 * vector_score if query_vector else lexical
            hits.append(
                SearchHit(
                    path=str(row["path"]),
                    snippet=str(row["text"])[:MAX_PASSAGE_CHARS],
                    score=round(score, 4),
                    bm25_score=round(bm25, 4),
                    vector_score=round(vector_score, 4),
                    source="hybrid" if query_vector else "bm25",
                )
            )
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:limit]

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            passages = conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
            vectors = conn.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
        return {
            "index_path": str(self.db_path),
            "files": int(files),
            "passages": int(passages),
            "vectors": int(vectors),
            "embedding_model": self.embedding_model(),
        }


def logger_debug(message: str) -> None:
    import logging

    logging.getLogger("murmur_ai.memory.semantic_index").debug(message)


# Convenience singletons used by the voice tool.
def get_index() -> SemanticIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = SemanticIndex()
    return _INDEX


_INDEX: Optional[SemanticIndex] = None
