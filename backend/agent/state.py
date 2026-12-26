"""Typed WebSocket protocol + in-memory session state.

These Pydantic models mirror `src/lib/websocket.ts` in the HUD. Everything is
ephemeral and local; nothing is persisted to disk or sent off-machine.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict

from agent.plan_preview import PlanPreview


class ClientMessage(BaseModel):
    """Messages the HUD (or any local client) may send to the sidecar."""

    model_config = ConfigDict(extra="ignore")

    type: Literal[
        "ping", "state", "text_input", "audio_chunk", "confirm",
        "guidance_response", "abort_automation", "set_listening_mode",
        "update_available", "update_confirm", "update_status", "permission_status", "be_quiet",
        "set_muted", "describe_screen", "run_diagnostics", "cue",
        "stream_start", "stream_stop", "stream_config",
    ]
    text: str | None = None
    muted: bool | None = None
    data: str | None = None  # base64 audio chunk
    request_id: str | None = None
    approved: bool | None = None
    mode: str | None = None  # "active" | "sleep"
    version: str | None = None  # update notification
    notes: str | None = None    # release summary
    detail: str | None = None   # update error/offline detail
    focus: str | None = None    # describe_screen focus variant
    enabled: bool | None = None  # autostart / toggle state
    permissions: dict | None = None  # OS permission diagnostics from the shell


class ServerMessage(BaseModel):
    """Messages the sidecar sends back to the HUD."""

    type: Literal[
        "pong",
        "state",
        "text_output",
        "audio_ack",
        "confirmation_required",
        "guidance_required",
        "automation_stopped",
        "progress",
        "pull_progress",
        "pull_complete",
        "error",
        "info",
        "update_available",
        "update_install",
        "update_check_request",
        "transcript",
        "activity",
        "cursor",
        "annotation",
        "autostart",
        "stream_frame",
        "stream_status",
    ]
    ts: float | None = None
    status: str | None = None
    uptime_s: int | None = None
    text: str | None = None
    chunks: int | None = None
    amplitude: float | None = None
    percent: int | None = None
    request_id: str | None = None
    description: str | None = None
    command: str | None = None
    model: str | None = None
    detail: str | None = None
    role: str | None = None      # transcript speaker (user | assistant | system)
    enabled: bool | None = None  # autostart state mirrored from the shell
    version: str | None = None   # update notification
    notes: str | None = None     # spoken release summary
    x: int | None = None         # cursor overlay: physical screen pixel
    y: int | None = None
    kind: str | None = None      # click | drag | type, or annotation shape
    w: int | None = None         # annotation box width (physical px)
    h: int | None = None         # annotation box height (physical px)
    color: str | None = None     # annotation color token: blue | red
    # Stream frame fields
    stream_enabled: bool | None = None  # stream_status: whether streaming is active
    target_fps: int | None = None       # stream_status: requested FPS
    max_dim: int | None = None          # stream_status: capture cap
    data: str | None = None             # stream_frame: base64 JPEG payload
    width: int | None = None            # stream_frame: capture width
    height: int | None = None           # stream_frame: capture height
    ts: float | None = None

    def to_json(self) -> str:
        return self.model_dump_json(exclude_none=True)


@dataclass(frozen=True)
class StepEntry:
    """One compact line of a multi-step task's working memory."""

    step_index: int
    subgoal: str
    tool_used: str
    target: str
    screen_changed: bool
    result_summary: str

    def spoken(self) -> str:
        change = "changed" if self.screen_changed else "no visual change"
        return (
            f"Step {self.step_index}: {self.subgoal}. "
            f"Used {self.tool_used} on {self.target or 'screen'} ({change}). "
            f"{self.result_summary}"
        )


@dataclass
class StepLedger:
    """Bounded record of what has already happened in the active task.

    This is working memory passed back into each VLM iteration so a local model
    does not repeat a successful action or lose track of remaining subgoals.
    Only the most recent ``max_entries`` lines are kept to avoid context bloat.
    """

    entries: list[StepEntry] = field(default_factory=list)
    max_entries: int = 8

    def record(
        self,
        step_index: int,
        subgoal: str,
        tool_used: str,
        target: str,
        screen_changed: bool,
        result_summary: str,
    ) -> StepEntry:
        entry = StepEntry(
            step_index=step_index,
            subgoal=str(subgoal)[:120],
            tool_used=str(tool_used)[:40],
            target=str(target)[:120],
            screen_changed=bool(screen_changed),
            result_summary=" ".join(str(result_summary).split())[:160],
        )
        self.entries.append(entry)
        if len(self.entries) > self.max_entries:
            self.entries = self.entries[-self.max_entries:]
        return entry

    def clear(self) -> None:
        self.entries.clear()

    def prompt_section(self) -> str:
        """Compact ledger text for a VLM prompt, newest last."""
        if not self.entries:
            return ""
        lines = [entry.spoken() for entry in self.entries]
        return "Steps already taken:\n" + "\n".join(lines) + "\nDo not repeat a completed step."


@dataclass
class ConfirmationRequest:
    request_id: str
    description: str
    command: str
    created_at: float = field(default_factory=time.monotonic)


@dataclass
class SessionState:
    """Per-connection conversational + agent state."""

    started_at: float = field(default_factory=time.monotonic)
    turns: list[dict[str, str]] = field(default_factory=list)
    pending: dict[str, ConfirmationRequest] = field(default_factory=dict)
    # Held, single-use plan preview. Cleared on approval, adjustment cancel, or
    # any unrelated utterance so a stale "yes" never executes an old plan.
    pending_plan: PlanPreview | None = None
    audio_chunks: int = 0
    # Lightweight per-session context for pronoun/"this"/"it" resolution.
    context: dict[str, object] = field(default_factory=dict)

    def remember(self, key: str, value: object) -> None:
        self.context[key] = value

    def recall(self, key: str) -> object | None:
        return self.context.get(key)

    def uptime(self) -> int:
        return int(time.monotonic() - self.started_at)

    def add_turn(self, role: str, content: str) -> None:
        self.turns.append({"role": role, "content": content})
        # Bound memory: keep the most recent 40 turns.
        if len(self.turns) > 40:
            self.turns = self.turns[-40:]
