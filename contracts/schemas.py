"""Frozen shared data contracts, Pydantic RuleDSL, and constants for NCCI editing.

All HCPCS/CPT codes are normalized to 5-character uppercase strings preserving
leading zeros (e.g., "00100"). Dates are stored as YYYYMMDD Int32-compatible
integers; active/open deletion dates use the sentinel 99991231.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Quarter, Version, and Setting Constants
# ---------------------------------------------------------------------------

ACTIVE_QUARTER: str = "2026Q4"
STAGING_QUARTER: str = "2027Q1"
DELETION_SENTINEL: int = 99991231

VERSION_TO_QUARTER: dict[str, str] = {
    "v321r0": "2026Q2",
    "v322r0": "2026Q3",
    "v323r0": "2026Q4",
    "v330r0": "2027Q1",
    "v331r0": "2027Q2",
}

QUARTER_TO_VERSION: dict[str, str] = {q: v for v, q in VERSION_TO_QUARTER.items()}

PREFIX_TO_SETTING: dict[str, str] = {
    "ccipra": "practitioner",
    "ccioph": "hospital",
}

VALID_SETTINGS: frozenset[str] = frozenset({"practitioner", "hospital", "dme"})

RULE_TYPES: frozenset[str] = frozenset(
    {"PTP_PAIR", "MUE_LIMIT", "MODIFIER_REQUIRED", "CODE_EXCLUSION"}
)

# Exact 44 official NCCI-associated bypass modifiers allowed for CCMI = 1 pairs.
# Non-bypass modifiers such as 22, 26, and TC are intentionally excluded.
NCCI_BYPASS_MODIFIERS: frozenset[str] = frozenset(
    {
        # Eyelids (4)
        "E1", "E2", "E3", "E4",
        # Fingers (10)
        "FA", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9",
        # Toes (10)
        "TA", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9",
        # Laterality (2)
        "LT", "RT",
        # Coronary arteries (5)
        "LC", "LD", "RC", "LM", "RI",
        # Distinct / separate service modifiers (9)
        "24", "25", "57", "58", "78", "79", "27", "59", "91",
        # X{EPSU} modifiers (4)
        "XE", "XS", "XP", "XU",
    }
)
assert len(NCCI_BYPASS_MODIFIERS) == 44, f"Expected 44 bypass modifiers, got {len(NCCI_BYPASS_MODIFIERS)}"


# ---------------------------------------------------------------------------
# Lightweight Normalization Helpers
# ---------------------------------------------------------------------------

def normalize_code(code: str) -> str:
    """Normalize a CPT/HCPCS code to a 5-char uppercase string preserving leading zeros."""
    cleaned = str(code).strip().upper()
    if cleaned.isdigit() and len(cleaned) < 5:
        cleaned = cleaned.zfill(5)
    return cleaned


def normalize_modifier(mod: str) -> str:
    """Normalize a CPT/HCPCS modifier to a 2-char uppercase string."""
    return str(mod).strip().upper()


def dos_to_quarter(dos: int) -> str:
    """Convert a YYYYMMDD integer date of service to a quarter string like '2026Q4'."""
    year = dos // 10000
    month = (dos // 100) % 100
    quarter = (month - 1) // 3 + 1
    return f"{year}Q{quarter}"


# ---------------------------------------------------------------------------
# Hot-Path Claim & Edit Contracts (NamedTuple for zero-overhead immutability)
# ---------------------------------------------------------------------------

class ClaimLine(NamedTuple):
    """Single claim line passed through the deterministic hot-path evaluator."""

    claim_id: str
    line_num: int
    beneficiary_id: str
    provider_id: str
    claim_setting: str  # "practitioner" | "hospital" | "dme"
    dos: int  # YYYYMMDD integer
    hcpcs_code: str  # 5-char uppercase string preserving leading zeros
    modifiers: tuple[str, ...]
    units: int


class FiredEdit(NamedTuple):
    """Deterministic edit fired for a claim line (with lazy explanation)."""

    claim_id: str
    line_num: int
    beneficiary_id: str
    provider_id: str
    claim_setting: str
    dos: int
    quarter: str
    hcpcs_code: str
    edit_type: str  # "PTP" | "MUE" | "CUSTOM_PTP_PAIR" | "CUSTOM_MUE_LIMIT" | "CUSTOM_MODIFIER_REQUIRED" | "CUSTOM_CODE_EXCLUSION"
    rule_id: str
    cms_table_version: str
    action: str  # "DENY" | "FLAG" | "REVIEW"
    severity: str  # "ERROR" | "WARNING" | "INFO"
    explanation: str
    paired_code: str = ""
    modifier_indicator: int = -1
    mue_limit: int = -1
    mai: int = -1
    submitted_units: int = 0


# ---------------------------------------------------------------------------
# Strict Pydantic Rule DSL (shared across Rule Studio & Gemini structured output)
# ---------------------------------------------------------------------------

class RuleDSL(BaseModel):
    """Strict canonical DSL schema for custom payer/compliance rules."""

    rule_type: Literal["PTP_PAIR", "MUE_LIMIT", "MODIFIER_REQUIRED", "CODE_EXCLUSION"]
    name: str
    setting: Literal["all", "practitioner", "hospital", "dme"] = "all"
    effective_date: int = 20261001
    deletion_date: int = DELETION_SENTINEL
    col1_code: str = ""
    col2_code: str = ""
    modifier_indicator: int = 0  # 0 = always deny, 1 = bypass modifier allowed
    mue_value: int = 0
    mai: int = 1  # 1 = per line, 2/3 = per DOS aggregation
    required_modifiers: list[str] = Field(default_factory=list)
    action: Literal["DENY", "FLAG", "REVIEW"] = "DENY"
    description: str = ""
    rationale: str = ""


# ---------------------------------------------------------------------------
# Rule Studio & Simulation Contracts (frozen slotted dataclasses)
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class CustomRuleSpec:
    """Canonical frozen specification for a custom payer/compliance rule."""

    rule_id: str
    version: int
    name: str
    rule_type: str  # "PTP_PAIR" | "MUE_LIMIT" | "MODIFIER_REQUIRED" | "CODE_EXCLUSION"
    status: str  # "DRAFT" | "ACTIVE" | "RETIRED"
    setting: str  # "all" | "practitioner" | "hospital" | "dme"
    effective_date: int  # YYYYMMDD
    deletion_date: int = DELETION_SENTINEL  # YYYYMMDD
    col1_code: str = ""
    col2_code: str = ""
    modifier_indicator: int = 0
    mue_value: int = 0
    mai: int = 1
    required_modifiers: tuple[str, ...] = ()
    action: str = "DENY"
    description: str = ""
    rationale: str = ""
    source_text: str = ""
    compiler_backend: str = "deterministic_fallback"


@dataclass(frozen=True, slots=True)
class ConflictItem:
    """Single duplicate, overlap, or contradiction finding."""

    conflict_type: str  # "DUPLICATE" | "OVERLAP" | "CONTRADICTION" | "STRICTER" | "LOOSER" | "SELF_REFERENCE"
    severity: str  # "ERROR" | "WARNING" | "INFO"
    source: str  # "CMS_PTP" | "CMS_MUE" | "CUSTOM_RULE"
    existing_rule_id: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConflictReport:
    """Static conflict & duplicate analysis report for a candidate CustomRuleSpec."""

    rule_id: str
    has_conflicts: bool
    has_blocking_conflicts: bool
    conflicts: tuple[ConflictItem, ...] = ()
    summary: str = ""


@dataclass(frozen=True, slots=True)
class SimulationSample:
    """Sample claim line impacted by a simulated rule change."""

    claim_id: str
    line_num: int
    dos: int
    claim_setting: str
    hcpcs_code: str
    paired_code: str
    rule_id: str
    edit_type: str
    change_type: str  # "NEWLY_FIRED" | "SUPPRESSED"
    explanation: str


@dataclass(frozen=True, slots=True)
class SimulationReport:
    """Shadow dry-run simulation impact report on a historical claim slice."""

    rule_id: str
    lines_evaluated: int
    before_edit_count: int
    after_edit_count: int
    delta_count: int
    delta_pct: float
    newly_fired_count: int
    suppressed_count: int
    top_affected_codes: tuple[tuple[str, int], ...] = ()
    samples_newly_fired: tuple[SimulationSample, ...] = ()
    samples_suppressed: tuple[SimulationSample, ...] = ()
    elapsed_ms: float = 0.0


# ---------------------------------------------------------------------------
# Tier 2 AI Copilot & Policy RAG Contracts (frozen slotted dataclasses)
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class PolicyCitation:
    """Grounded citation returned by the Policy RAG store (Qdrant or TF-IDF fallback)."""

    doc_id: str
    title: str
    section: str
    excerpt: str
    payer: str = "medicare"
    claim_setting: str = "all"
    effective_quarter: str = ACTIVE_QUARTER
    score: float = 0.0
    source_file: str = ""


@dataclass(frozen=True, slots=True)
class AuditReport:
    """On-demand Copilot claim audit report combining Tier 1 edits + Policy RAG."""

    claim_id: str
    verdict: str  # "APPROVE" | "REVIEW" | "DENY"
    confidence: float
    summary: str
    deterministic_edits: tuple[FiredEdit, ...] = ()
    citations: tuple[PolicyCitation, ...] = ()
    recommended_actions: tuple[str, ...] = ()
    backend: str = "deterministic_fallback"  # "gemini" | "deterministic_fallback"
    model: str = ""
    tool_calls_used: tuple[str, ...] = ()
