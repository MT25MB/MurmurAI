"""Local memory vault and optional semantic document index."""

from .vault import DEFAULT_PATH, PRIVATE_RE, MemoryVault

__all__ = ["MemoryVault", "DEFAULT_PATH", "PRIVATE_RE"]
