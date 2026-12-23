"""Lightweight hot-path models and helpers for the deterministic NCCI engine."""

from __future__ import annotations

from dataclasses import dataclass, field

from contracts.schemas import (
    ACTIVE_QUARTER,
    DELETION_SENTINEL,
    NCCI_BYPASS_MODIFIERS,
    QUARTER_TO_VERSION,
    STAGING_QUARTER,
    VALID_SETTINGS,
    VERSION_TO_QUARTER,
    ClaimLine,
    CustomRuleSpec,
    FiredEdit,
    dos_to_quarter,
    normalize_code,
    normalize_modifier,
)

# Defensive invariant: non-bypass modifiers must never suppress CCMI = 1 edits.
_NON_BYPASS_GUARD = ("22", "26", "TC")
for _mod in _NON_BYPASS_GUARD:
    if _mod in NCCI_BYPASS_MODIFIERS:
        raise RuntimeError(f"Non-bypass modifier {_mod!r} found in NCCI_BYPASS_MODIFIERS")

# Compact primitive tuples used inside O(1) lookup dicts on the hot path.
PTPEntry = tuple[int, int, int]  # (effective_date, deletion_date, modifier_indicator)
MUEEntry = tuple[int, int]  # (mue_value, mai)

_BYPASS_MODIFIERS = NCCI_BYPASS_MODIFIERS


def has_bypass_modifier(modifiers: tuple[str, ...]) -> bool:
    """Return True if any modifier is an official NCCI-associated bypass modifier."""
    if not modifiers:
        return False
    for mod in modifiers:
        if mod in _BYPASS_MODIFIERS:
            return True
    return False


def find_bypass_modifiers(modifiers: tuple[str, ...]) -> tuple[str, ...]:
    """Return all official NCCI bypass modifiers present on a claim line."""
    return tuple(m for m in modifiers if m in _BYPASS_MODIFIERS)


def parse_mai(raw: int | str | None) -> int:
    """Extract numeric MAI indicator (1, 2, or 3) from an int or verbose CMS string."""
    if isinstance(raw, int):
        if raw in (1, 2, 3):
            return raw
        return 1
    if raw is None:
        return 1
    text = str(raw).strip()
    if not text:
        return 1
    first = text[0]
    if first in ("1", "2", "3"):
        return int(first)
    for token in text.split():
        if token in ("1", "2", "3"):
            return int(token)
    return 1


@dataclass(frozen=True, slots=True)
class ReloadEvent:
    """Immutable audit record of a snapshot load, quarter reload, or rule swap."""

    event_type: str  # "startup" | "quarter_reload" | "custom_rules_swap" | "register_tables"
    quarter: str
    version: str
    snapshot_version: int
    started_at: float
    completed_at: float
    duration_ms: float
    ptp_rows: int
    mue_rows: int
    custom_rule_count: int
    status: str = "OK"  # "OK" | "ERROR"
    error: str = ""


@dataclass(slots=True)
class StreamMetrics:
    """Aggregated telemetry collected during a streaming audit run."""

    lines_processed: int = 0
    encounters_processed: int = 0
    elapsed_s: float = 0.0
    lines_per_sec: float = 0.0
    fired_edits: int = 0
    dropped_lines: int = 0
    quarter_counts: dict[str, int] = field(default_factory=dict)
    edit_type_counts: dict[str, int] = field(default_factory=dict)
    reload_events_during_run: int = 0
    snapshot_version_start: int = 0
    snapshot_version_end: int = 0
    unloaded_quarter_lines: int = 0

    def to_dict(self) -> dict[str, object]:
        """Serialize metrics cleanly for JSON API responses and benchmarks."""
        return {
            "lines_processed": self.lines_processed,
            "encounters_processed": self.encounters_processed,
            "elapsed_s": round(self.elapsed_s, 4),
            "lines_per_sec": round(self.lines_per_sec, 1),
            "fired_edits": self.fired_edits,
            "dropped_lines": self.dropped_lines,
            "quarter_counts": dict(self.quarter_counts),
            "edit_type_counts": dict(self.edit_type_counts),
            "reload_events_during_run": self.reload_events_during_run,
            "snapshot_version_start": self.snapshot_version_start,
            "snapshot_version_end": self.snapshot_version_end,
            "unloaded_quarter_lines": self.unloaded_quarter_lines,
        }


__all__ = [
    "ACTIVE_QUARTER",
    "DELETION_SENTINEL",
    "NCCI_BYPASS_MODIFIERS",
    "QUARTER_TO_VERSION",
    "STAGING_QUARTER",
    "VALID_SETTINGS",
    "VERSION_TO_QUARTER",
    "ClaimLine",
    "CustomRuleSpec",
    "FiredEdit",
    "MUEEntry",
    "PTPEntry",
    "ReloadEvent",
    "StreamMetrics",
    "dos_to_quarter",
    "find_bypass_modifiers",
    "has_bypass_modifier",
    "normalize_code",
    "normalize_modifier",
    "parse_mai",
]
