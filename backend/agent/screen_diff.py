"""Post-action screen verification using pixel diffs and perceptual hashing.

An action is not assumed successful just because it did not throw. This module
compares before/after frames at multiple granularities:

1. Pixel diff: a downscaled grayscale mean-absolute-difference, good for
   detecting any UI motion (typing, menus opening, pop-ups appearing).
2. Average hash (aHash): robust to minor compression noise and small
   repositioning; catches changes the pixel diff might smooth over.
3. Structural region diff: splits the screen into a 4x4 grid and reports
   which regions changed, so the VLM can reason about *where* the change
   happened instead of just *that* it changed.

All of this is local, offline, and dependency-light (PIL + numpy only).
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from enum import Enum

from PIL import Image

try:  # pragma: no cover - numpy is a hard dependency of PIL-heavy code paths
    import numpy as np
except Exception:  # pragma: no cover
    np = None  # type: ignore

logger = logging.getLogger("murmur_ai.agent.screen_diff")

# Actions that legitimately leave the screen pixel-unchanged.
NO_VISUAL_CHANGE_ACTIONS = {"wait", "read", "think", "sleep", "scroll", "status"}

MAX_DIM = 320
GRID = 4  # 4x4 structural grid for region-level change reporting


class ScreenVerdict(str, Enum):
    CHANGED = "changed"
    NO_CHANGE = "no_change"
    ERROR = "error"


@dataclass
class DiffReport:
    """Detailed result of comparing two screens."""

    verdict: ScreenVerdict
    changed: bool
    satisfied: bool
    action: str
    expected: str
    mean_abs_diff: float          # 0..255 average pixel difference
    changed_fraction: float       # 0..1 fraction of pixels above threshold
    hash_distance: int            # 0..64 average-hash bit difference
    changed_regions: list[tuple[int, int]]  # (row, col) grid cells that changed
    region_summary: str           # human-readable "top-left, bottom-right" etc.


def _frame(png: bytes, size: tuple[int, int] = (MAX_DIM, MAX_DIM)):
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("L")
    image = image.resize(size, Image.LANCZOS)
    return image


def _average_hash(image) -> int:
    """64-bit average hash of an 8x8 grayscale image."""
    small = image.resize((8, 8), Image.LANCZOS)
    if np is not None:
        pixels = np.asarray(small).ravel()
        avg = float(pixels.mean())
        bits = 0
        for pixel in pixels:
            bits = (bits << 1) | (1 if pixel >= avg else 0)
        return bits
    # Fallback without numpy (Pillow < 9.x path).
    pixels = list(small.getdata())
    avg = sum(pixels) / len(pixels)
    bits = 0
    for pixel in pixels:
        bits = (bits << 1) | (1 if pixel >= avg else 0)
    return bits


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _region_hashes(image) -> list[list[int]]:
    """Average hash for each cell of a GRID x GRID overlay."""
    from PIL import Image

    w, h = image.size
    cell_w, cell_h = w // GRID, h // GRID
    hashes = []
    for row in range(GRID):
        row_hashes = []
        for col in range(GRID):
            box = (col * cell_w, row * cell_h, (col + 1) * cell_w, (row + 1) * cell_h)
            cell = image.crop(box).resize((8, 8), Image.LANCZOS)
            row_hashes.append(_average_hash(cell))
        hashes.append(row_hashes)
    return hashes


def diff_screens(
    before: bytes,
    after: bytes,
    threshold: float = 0.02,
    hash_threshold: int = 4,
) -> ScreenVerdict:
    """Compare two screens and return a ScreenVerdict (backward-compatible).

    For detailed diagnostics (mean pixel diff, hash distance, region map),
    call ``diff_screens_detailed`` instead.
    """
    return diff_screens_detailed(before, after, threshold, hash_threshold).verdict


def diff_screens_detailed(
    before: bytes,
    after: bytes,
    threshold: float = 0.02,
    hash_threshold: int = 4,
) -> DiffReport:
    try:
        before_img = _frame(before)
        after_img = _frame(after)

        a = np.asarray(before_img, dtype=np.int16)
        b = np.asarray(after_img, dtype=np.int16)

        if a.shape != b.shape:
            return DiffReport(
                verdict=ScreenVerdict.CHANGED,
                changed=True,
                satisfied=True,
                action="",
                expected="",
                mean_abs_diff=255.0,
                changed_fraction=1.0,
                hash_distance=64,
                changed_regions=[(r, c) for r in range(GRID) for c in range(GRID)],
                region_summary="entire screen",
            )

        diff = np.abs(a - b)
        changed_mask = diff > 24
        changed_fraction = float(np.mean(changed_mask))
        mean_abs_diff = float(np.mean(diff))

        before_hash = _average_hash(before_img)
        after_hash = _average_hash(after_img)
        hash_distance = _hamming(before_hash, after_hash)

        # Structural region report: which grid cells changed perceptually.
        before_regions = _region_hashes(before_img)
        after_regions = _region_hashes(after_img)
        changed_regions: list[tuple[int, int]] = []
        for r in range(GRID):
            for c in range(GRID):
                if _hamming(before_regions[r][c], after_regions[r][c]) >= hash_threshold:
                    changed_regions.append((r, c))

        region_summary = _describe_regions(changed_regions)

        pixel_changed = changed_fraction > threshold
        perceptually_changed = hash_distance >= hash_threshold
        changed = pixel_changed or perceptually_changed

        verdict = ScreenVerdict.CHANGED if changed else ScreenVerdict.NO_CHANGE

        return DiffReport(
            verdict=verdict,
            changed=changed,
            satisfied=changed,  # caller overlays action-specific rules
            action="",
            expected="",
            mean_abs_diff=mean_abs_diff,
            changed_fraction=changed_fraction,
            hash_distance=hash_distance,
            changed_regions=changed_regions,
            region_summary=region_summary,
        )
    except Exception as exc:  # pragma: no cover - corrupt screenshot
        logger.debug("Screen diff failed: %s", exc, exc_info=True)
        return DiffReport(
            verdict=ScreenVerdict.ERROR,
            changed=False,
            satisfied=False,
            action="",
            expected="",
            mean_abs_diff=0.0,
            changed_fraction=0.0,
            hash_distance=0,
            changed_regions=[],
            region_summary="unknown",
        )


def _describe_regions(regions: list[tuple[int, int]]) -> str:
    if not regions:
        return "no region"
    if len(regions) >= GRID * GRID:
        return "entire screen"
    # Group adjacent cells into simple named zones.
    zone_names = []
    top = [c for r, c in regions if r < GRID // 2]
    bottom = [c for r, c in regions if r >= GRID // 2]
    left = [c for r, c in regions if c < GRID // 2]
    right = [c for r, c in regions if c >= GRID // 2]
    if top:
        zone_names.append("top")
    if bottom:
        zone_names.append("bottom")
    if left:
        zone_names.append("left")
    if right:
        zone_names.append("right")
    if not zone_names:
        zone_names.append("scattered")
    return ", ".join(zone_names)


def verify_action(
    action: str,
    before: bytes,
    after: bytes,
    expected: str | None = None,
    threshold: float = 0.02,
) -> dict:
    """Combine a before/after diff with the action's expected visual effect.

    Returns a dict with the legacy keys plus a ``report`` field holding the
    full DiffReport for richer VLM reasoning.
    """
    report = diff_screens_detailed(before, after, threshold)
    changed = report.changed
    expects_none = bool(expected and "no visual change" in expected.lower())
    allowed_static = action.lower() in NO_VISUAL_CHANGE_ACTIONS or expects_none
    satisfied = (
        report.verdict == ScreenVerdict.ERROR
        or changed
        or allowed_static
    )
    return {
        "verdict": report.verdict,
        "changed": changed,
        "satisfied": satisfied,
        "action": action,
        "expected": expected or "",
        "mean_abs_diff": report.mean_abs_diff,
        "changed_fraction": report.changed_fraction,
        "hash_distance": report.hash_distance,
        "changed_regions": report.changed_regions,
        "region_summary": report.region_summary,
        "report": report,
    }
