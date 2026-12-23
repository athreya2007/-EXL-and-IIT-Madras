"""Canonical Rule DSL supporting PTP_PAIR, MUE_LIMIT, MODIFIER_REQUIRED, and CODE_EXCLUSION.

Provides validation, normalization (5-char uppercase CPT/HCPCS preserving leading zeros,
uppercase 2-char modifiers), dict serialization, and lossless conversion to/from both
``contracts.schemas.CustomRuleSpec`` and Pydantic ``contracts.schemas.RuleDSL``.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from contracts.schemas import (
    DELETION_SENTINEL,
    RULE_TYPES,
    VALID_SETTINGS,
    CustomRuleSpec,
    RuleDSL as PydanticRuleDSL,
    normalize_code,
    normalize_modifier,
)

VALID_RULE_STATUSES: frozenset[str] = frozenset({"DRAFT", "ACTIVE", "RETIRED"})
VALID_ACTIONS: frozenset[str] = frozenset({"DENY", "FLAG", "REVIEW"})
VALID_DSL_SETTINGS: frozenset[str] = VALID_SETTINGS | {"all"}
_CODE_RE = re.compile(r"^[A-Z0-9]{5}$")
_MOD_RE = re.compile(r"^[A-Z0-9]{2}$")
_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")


def _normalize_date(value: Any, *, default: int | None = None) -> int:
    """Normalize a YYYYMMDD integer or ISO/slash date string to YYYYMMDD int."""
    if value is None or value == "":
        if default is not None:
            return default
        raise ValueError("Date value is required")
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text == "*":
        return DELETION_SENTINEL
    iso = re.sub(r"[-/]", "", text)
    if iso.isdigit() and len(iso) == 8:
        return int(iso)
    raise ValueError(f"Invalid date format: {value!r} (expected YYYYMMDD or YYYY-MM-DD)")


def _is_valid_yyyymmdd(date_int: int) -> bool:
    if date_int == DELETION_SENTINEL:
        return True
    s = str(date_int)
    m = _DATE_RE.match(s)
    if not m:
        return False
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return 1900 <= year <= 2999 and 1 <= month <= 12 and 1 <= day <= 31


def normalize_setting(setting: str | None) -> str:
    """Normalize claim setting string to one of 'all', 'practitioner', 'hospital', 'dme'."""
    if not setting:
        return "all"
    s = str(setting).strip().lower()
    if s in {"all", "any", "both", "global", "*"}:
        return "all"
    if s in {"pra", "prac", "practitioner", "physician", "office", "carrier", "part_b"}:
        return "practitioner"
    if s in {"oph", "opps", "hospital", "outpatient", "facility"}:
        return "hospital"
    if s in {"dme", "dmepos", "durable"}:
        return "dme"
    return s


def normalize_code_optional(code: str | None) -> str:
    if not code:
        return ""
    cleaned = str(code).strip()
    if not cleaned:
        return ""
    return normalize_code(cleaned)


def normalize_modifiers(mods: Any) -> tuple[str, ...]:
    """Normalize modifiers from tuple/list/string to deduplicated order-preserving tuple."""
    if not mods:
        return ()
    if isinstance(mods, str):
        raw_items = re.split(r"[\s,;/|]+", mods.strip())
    else:
        raw_items = [str(m) for m in mods]
    seen: set[str] = set()
    out: list[str] = []
    for item in raw_items:
        norm = normalize_modifier(item)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return tuple(out)


def generate_rule_id(rule_type: str, prefix: str = "CUST") -> str:
    """Generate a readable custom rule ID."""
    tag = rule_type.replace("_", "-")[:8].upper()
    short = uuid.uuid4().hex[:6].upper()
    return f"{prefix}-{tag}-{short}"


@dataclass(slots=True)
class RuleDSL:
    """Mutable builder/canonical representation of a custom editing rule DSL."""

    rule_type: str
    name: str = ""
    rule_id: str = ""
    version: int = 1
    status: str = "DRAFT"
    setting: str = "all"
    effective_date: int = 20261001
    deletion_date: int = DELETION_SENTINEL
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
    warnings: list[str] = field(default_factory=list)

    def normalize(self) -> RuleDSL:
        """Normalize all fields in place and return self."""
        self.rule_type = str(self.rule_type).strip().upper()
        if not self.rule_id:
            self.rule_id = generate_rule_id(self.rule_type or "RULE")
        else:
            self.rule_id = str(self.rule_id).strip().upper()
        self.version = max(1, int(self.version))
        self.status = str(self.status or "DRAFT").strip().upper()
        self.setting = normalize_setting(self.setting)
        self.effective_date = _normalize_date(self.effective_date, default=20261001)
        self.deletion_date = _normalize_date(self.deletion_date, default=DELETION_SENTINEL)
        self.col1_code = normalize_code_optional(self.col1_code)
        self.col2_code = normalize_code_optional(self.col2_code)
        self.modifier_indicator = int(self.modifier_indicator) if self.modifier_indicator is not None else 0
        self.mue_value = int(self.mue_value) if self.mue_value is not None else 0
        self.mai = int(self.mai) if self.mai is not None else 1
        self.required_modifiers = normalize_modifiers(self.required_modifiers)
        self.action = str(self.action or "DENY").strip().upper()
        self.name = (self.name or self._default_name()).strip()
        self.description = (self.description or self._default_description()).strip()
        self.rationale = (self.rationale or "").strip()
        self.source_text = (self.source_text or "").strip()
        self.compiler_backend = (self.compiler_backend or "deterministic_fallback").strip()
        return self

    def _default_name(self) -> str:
        if self.rule_type == "PTP_PAIR":
            return f"PTP {self.col1_code}/{self.col2_code}"
        if self.rule_type == "MUE_LIMIT":
            return f"MUE {self.col1_code} <= {self.mue_value}"
        if self.rule_type == "MODIFIER_REQUIRED":
            mods = "/".join(self.required_modifiers) or "MOD"
            return f"Require {mods} on {self.col1_code}"
        if self.rule_type == "CODE_EXCLUSION":
            if self.col2_code:
                return f"Exclude {self.col2_code} with {self.col1_code}"
            return f"Exclude {self.col1_code}"
        return f"Custom rule {self.rule_id}"

    def _default_description(self) -> str:
        if self.rule_type == "PTP_PAIR":
            ccmi_desc = (
                "bypass modifiers not allowed (always deny)"
                if self.modifier_indicator == 0
                else "bypass modifier allowed"
            )
            return (
                f"Do not pay {self.col2_code} when billed with {self.col1_code} "
                f"on same beneficiary/DOS ({ccmi_desc})."
            )
        if self.rule_type == "MUE_LIMIT":
            scope = "per line" if self.mai == 1 else "per DOS aggregated"
            return f"Limit {self.col1_code} to max {self.mue_value} units ({scope}, MAI {self.mai})."
        if self.rule_type == "MODIFIER_REQUIRED":
            mods = ", ".join(self.required_modifiers)
            return f"Require modifier [{mods}] on {self.col1_code}."
        if self.rule_type == "CODE_EXCLUSION":
            if self.col2_code:
                return f"Exclude {self.col2_code} when billed with {self.col1_code}."
            return f"Exclude code {self.col1_code} ({self.setting})."
        return self.name

    def validate(self) -> list[str]:
        """Return list of validation error strings (empty if valid)."""
        self.normalize()
        errors: list[str] = []

        if self.rule_type not in RULE_TYPES:
            errors.append(f"rule_type must be one of {sorted(RULE_TYPES)}, got {self.rule_type!r}")
        if self.status not in VALID_RULE_STATUSES:
            errors.append(f"status must be one of {sorted(VALID_RULE_STATUSES)}, got {self.status!r}")
        if self.setting not in VALID_DSL_SETTINGS:
            errors.append(f"setting must be one of {sorted(VALID_DSL_SETTINGS)}, got {self.setting!r}")
        if self.action not in VALID_ACTIONS:
            errors.append(f"action must be one of {sorted(VALID_ACTIONS)}, got {self.action!r}")

        if not _is_valid_yyyymmdd(self.effective_date):
            errors.append(f"effective_date {self.effective_date} is not a valid YYYYMMDD date")
        if not _is_valid_yyyymmdd(self.deletion_date):
            errors.append(f"deletion_date {self.deletion_date} is not a valid YYYYMMDD date")
        if self.effective_date > self.deletion_date:
            errors.append(
                f"effective_date ({self.effective_date}) must be <= deletion_date ({self.deletion_date})"
            )

        if self.rule_type == "PTP_PAIR":
            if not _CODE_RE.match(self.col1_code):
                errors.append(f"PTP_PAIR requires valid 5-char col1_code, got {self.col1_code!r}")
            if not _CODE_RE.match(self.col2_code):
                errors.append(f"PTP_PAIR requires valid 5-char col2_code, got {self.col2_code!r}")
            if self.col1_code and self.col1_code == self.col2_code:
                errors.append(f"PTP_PAIR col1_code and col2_code cannot be identical ({self.col1_code})")
            if self.modifier_indicator not in (0, 1, 9):
                errors.append(f"PTP_PAIR modifier_indicator must be 0, 1, or 9, got {self.modifier_indicator}")

        elif self.rule_type == "MUE_LIMIT":
            if not _CODE_RE.match(self.col1_code):
                errors.append(f"MUE_LIMIT requires valid 5-char col1_code, got {self.col1_code!r}")
            if self.mue_value < 0:
                errors.append(f"MUE_LIMIT mue_value must be >= 0, got {self.mue_value}")
            if self.mai not in (1, 2, 3):
                errors.append(f"MUE_LIMIT mai must be 1, 2, or 3, got {self.mai}")

        elif self.rule_type == "MODIFIER_REQUIRED":
            if not _CODE_RE.match(self.col1_code):
                errors.append(f"MODIFIER_REQUIRED requires valid 5-char col1_code, got {self.col1_code!r}")
            if not self.required_modifiers:
                errors.append("MODIFIER_REQUIRED requires at least one modifier in required_modifiers")
            for mod in self.required_modifiers:
                if not _MOD_RE.match(mod):
                    errors.append(f"Invalid modifier format: {mod!r} (expected 2 alphanumeric chars)")

        elif self.rule_type == "CODE_EXCLUSION":
            if not _CODE_RE.match(self.col1_code):
                errors.append(f"CODE_EXCLUSION requires valid 5-char col1_code, got {self.col1_code!r}")
            if self.col2_code and not _CODE_RE.match(self.col2_code):
                errors.append(f"CODE_EXCLUSION col2_code must be empty or 5 chars, got {self.col2_code!r}")

        return errors

    def to_spec(self, *, status: str | None = None, version: int | None = None) -> CustomRuleSpec:
        """Convert validated DSL to frozen CustomRuleSpec."""
        self.normalize()
        return CustomRuleSpec(
            rule_id=self.rule_id,
            version=version if version is not None else self.version,
            name=self.name,
            rule_type=self.rule_type,
            status=(status.upper() if status else self.status),
            setting=self.setting,
            effective_date=self.effective_date,
            deletion_date=self.deletion_date,
            col1_code=self.col1_code,
            col2_code=self.col2_code,
            modifier_indicator=self.modifier_indicator,
            mue_value=self.mue_value,
            mai=self.mai,
            required_modifiers=self.required_modifiers,
            action=self.action,
            description=self.description,
            rationale=self.rationale,
            source_text=self.source_text,
            compiler_backend=self.compiler_backend,
        )

    def to_pydantic(self) -> PydanticRuleDSL:
        """Convert to strict Pydantic ``contracts.schemas.RuleDSL``."""
        self.normalize()
        return PydanticRuleDSL(
            rule_type=self.rule_type,  # type: ignore[arg-type]
            name=self.name,
            setting=self.setting,  # type: ignore[arg-type]
            effective_date=self.effective_date,
            deletion_date=self.deletion_date,
            col1_code=self.col1_code,
            col2_code=self.col2_code,
            modifier_indicator=self.modifier_indicator,
            mue_value=self.mue_value,
            mai=self.mai,
            required_modifiers=list(self.required_modifiers),
            action=self.action,  # type: ignore[arg-type]
            description=self.description,
            rationale=self.rationale,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize DSL to a JSON-friendly dictionary."""
        self.normalize()
        return {
            "rule_id": self.rule_id,
            "version": self.version,
            "name": self.name,
            "rule_type": self.rule_type,
            "status": self.status,
            "setting": self.setting,
            "effective_date": self.effective_date,
            "deletion_date": self.deletion_date,
            "col1_code": self.col1_code,
            "col2_code": self.col2_code,
            "modifier_indicator": self.modifier_indicator,
            "mue_value": self.mue_value,
            "mai": self.mai,
            "required_modifiers": list(self.required_modifiers),
            "action": self.action,
            "description": self.description,
            "rationale": self.rationale,
            "source_text": self.source_text,
            "compiler_backend": self.compiler_backend,
        }

    @classmethod
    def from_pydantic(
        cls,
        model: PydanticRuleDSL,
        *,
        rule_id: str = "",
        source_text: str = "",
        compiler_backend: str = "gemini",
    ) -> RuleDSL:
        """Build a RuleDSL from a Pydantic ``contracts.schemas.RuleDSL``."""
        return cls(
            rule_id=rule_id,
            rule_type=model.rule_type,
            name=model.name,
            setting=model.setting,
            effective_date=model.effective_date,
            deletion_date=model.deletion_date,
            col1_code=model.col1_code,
            col2_code=model.col2_code,
            modifier_indicator=model.modifier_indicator,
            mue_value=model.mue_value,
            mai=model.mai,
            required_modifiers=tuple(model.required_modifiers),
            action=model.action,
            description=model.description,
            rationale=model.rationale,
            source_text=source_text,
            compiler_backend=compiler_backend,
        ).normalize()

    @classmethod
    def from_spec(cls, spec: CustomRuleSpec) -> RuleDSL:
        """Build a RuleDSL from a frozen CustomRuleSpec."""
        return cls(
            rule_id=spec.rule_id,
            version=spec.version,
            name=spec.name,
            rule_type=spec.rule_type,
            status=spec.status,
            setting=spec.setting,
            effective_date=spec.effective_date,
            deletion_date=spec.deletion_date,
            col1_code=spec.col1_code,
            col2_code=spec.col2_code,
            modifier_indicator=spec.modifier_indicator,
            mue_value=spec.mue_value,
            mai=spec.mai,
            required_modifiers=tuple(spec.required_modifiers),
            action=spec.action,
            description=spec.description,
            rationale=spec.rationale,
            source_text=spec.source_text,
            compiler_backend=spec.compiler_backend,
        ).normalize()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RuleDSL:
        """Build a RuleDSL from a dictionary (e.g., API request or Gemini JSON output)."""
        return cls(
            rule_id=str(data.get("rule_id") or ""),
            version=int(data.get("version") or 1),
            name=str(data.get("name") or ""),
            rule_type=str(data.get("rule_type") or ""),
            status=str(data.get("status") or "DRAFT"),
            setting=str(data.get("setting") or "all"),
            effective_date=_normalize_date(data.get("effective_date"), default=20261001),
            deletion_date=_normalize_date(data.get("deletion_date"), default=DELETION_SENTINEL),
            col1_code=str(data.get("col1_code") or ""),
            col2_code=str(data.get("col2_code") or ""),
            modifier_indicator=int(data.get("modifier_indicator") if data.get("modifier_indicator") is not None else 0),
            mue_value=int(data.get("mue_value") if data.get("mue_value") is not None else 0),
            mai=int(data.get("mai") if data.get("mai") is not None else 1),
            required_modifiers=normalize_modifiers(data.get("required_modifiers")),
            action=str(data.get("action") or "DENY"),
            description=str(data.get("description") or ""),
            rationale=str(data.get("rationale") or ""),
            source_text=str(data.get("source_text") or ""),
            compiler_backend=str(data.get("compiler_backend") or "deterministic_fallback"),
        ).normalize()


def validate_rule_spec(spec: CustomRuleSpec) -> list[str]:
    """Validate a CustomRuleSpec and return error messages (empty list if valid)."""
    return RuleDSL.from_spec(spec).validate()


def dsl_to_spec(
    dsl: PydanticRuleDSL | RuleDSL,
    *,
    rule_id: str = "",
    version: int = 1,
    status: str = "DRAFT",
    source_text: str = "",
    compiler_backend: str = "deterministic_fallback",
) -> CustomRuleSpec:
    """Convert either a Pydantic ``contracts.schemas.RuleDSL`` or mutable ``RuleDSL`` to ``CustomRuleSpec``."""
    if isinstance(dsl, RuleDSL):
        builder = dsl.normalize()
        if rule_id:
            builder.rule_id = rule_id.strip().upper()
        if source_text:
            builder.source_text = source_text
        if compiler_backend:
            builder.compiler_backend = compiler_backend
        return builder.to_spec(status=status, version=version)
    return RuleDSL.from_pydantic(
        dsl,
        rule_id=rule_id,
        source_text=source_text,
        compiler_backend=compiler_backend,
    ).to_spec(status=status, version=version)


def spec_to_dsl(spec: CustomRuleSpec) -> PydanticRuleDSL:
    """Convert a frozen ``CustomRuleSpec`` to strict Pydantic ``contracts.schemas.RuleDSL``."""
    return RuleDSL.from_spec(spec).to_pydantic()
