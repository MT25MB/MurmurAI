"""Evidence ledger for completion claims.

A subgoal is only treated as finished when something was recorded as evidence:
a deterministic fact (the OS opened the app, the screen visibly changed, a
window title matched) or an explicit fresh-screen reflection by the VLM. The
completion message is gated on this ledger, so Murmur never speaks a plain
"task finished" when a step has no supporting evidence.

This is Murmur's lightweight take on NOCA's assessor: the model may propose
completion, but the recorded evidence decides what is claimed to the user.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Evidence:
    """One recorded reason to believe a subgoal is done."""

    subgoal_index: int
    subgoal: str
    observation_id: str
    source: str  # "deterministic" | "vlm"
    detail: str


@dataclass
class EvidenceLedger:
    """Bounded per-task list of evidence entries."""

    entries: list[Evidence] = field(default_factory=list)
    max_entries: int = 60

    def record(self, evidence: Evidence) -> Evidence:
        self.entries.append(evidence)
        if len(self.entries) > self.max_entries:
            self.entries = self.entries[-self.max_entries:]
        return evidence

    def for_subgoal(self, index: int) -> list[Evidence]:
        return [entry for entry in self.entries if entry.subgoal_index == int(index)]

    def clear(self) -> None:
        self.entries.clear()
