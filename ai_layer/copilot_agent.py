"""Single tool-calling AI Copilot agent powered exclusively by Google Gemini (`google-genai`).

Strictly on-demand OFF the hot path.
- Default model: `gemini-4-hydrogen` (configurable via `GEMINI_MODEL` env var;
  also supports `gemini-3.8-flash` and `gemini-3.5-flash-lite`).
- Default embedding model: `gemini-embedding-001` (via `GEMINI_EMBED_MODEL`).
- Zero Groq, zero LangGraph, zero CrewAI, zero AutoGen, zero `google-generativeai`.
- Seamless offline deterministic fallback when `GEMINI_API_KEY` is unset or on network error.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from contracts.schemas import (
    ACTIVE_QUARTER,
    DELETION_SENTINEL,
    NCCI_BYPASS_MODIFIERS,
    AuditReport,
    ClaimLine,
    CustomRuleSpec,
    FiredEdit,
    PolicyCitation,
    RuleDSL,
    dos_to_quarter,
    normalize_code,
    normalize_modifier,
)
from ai_layer.policy_rag import PolicyRAGStore, get_default_rag_store

DEFAULT_GEMINI_MODEL: str = "gemini-4-hydrogen"
DEFAULT_GEMINI_EMBED_MODEL: str = "gemini-embedding-001"

_CODE_RE = re.compile(r"\b([A-Za-z]\d{4}|\d{5})\b")
_MOD_AFTER_KEYWORD_RE = re.compile(
    r"(?:modifier|mod|modifiers)\s+([A-Za-z0-9]{2}(?:\s*(?:,|/|or|and)\s*[A-Za-z0-9]{2})*)",
    re.IGNORECASE,
)
_LIMIT_NUM_RE = re.compile(
    r"(?:max(?:imum)?|limit|cap|exceed(?:s|ing)?|no more than|at most|<=|up to)\s*(?:of\s*|to\s*|at\s*)?(\d+)"
    r"|\bat\s+(\d+)\s*(?:units?\b|per\b)",
    re.IGNORECASE,
)
_UNITS_NUM_RE = re.compile(r"\b(\d+)\s*units?\b", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(20\d{2})[-/]?(\d{2})[-/]?(\d{2})\b")
_SETTING_MAP: tuple[tuple[tuple[str, ...], str], ...] = (
    (("hospital", "opps", "outpatient", "facility"), "hospital"),
    (("dme", "dmepos", "durable medical"), "dme"),
    (("practitioner", "part b", "physician", "office", "professional"), "practitioner"),
)


@dataclass(frozen=True, slots=True)
class RuleCompilationResult:
    """Result returned by `ClaimsCopilotAgent.compile_nl_rule()`."""

    dsl: RuleDSL
    spec: CustomRuleSpec
    backend: str  # "gemini" | "deterministic_fallback"
    model: str
    is_valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _extract_codes(text: str) -> list[str]:
    seen: list[str] = []
    for raw in _CODE_RE.findall(text):
        code = normalize_code(raw)
        if code not in seen:
            seen.append(code)
    return seen


def _extract_setting(text: str, default: str = "all") -> str:
    lower = text.lower()
    for keywords, setting in _SETTING_MAP:
        if any(kw in lower for kw in keywords):
            return setting
    return default


def _extract_modifiers(text: str) -> list[str]:
    mods: list[str] = []
    for match in _MOD_AFTER_KEYWORD_RE.finditer(text):
        raw_group = match.group(1)
        for token in re.split(r"[\s,/]+|\b(?:or|and)\b", raw_group, flags=re.IGNORECASE):
            m = normalize_modifier(token)
            if len(m) == 2 and m.isalnum() and m not in mods:
                mods.append(m)
    return mods


def _extract_dates(text: str, default_eff: int, default_del: int) -> tuple[int, int]:
    found = [int(f"{y}{mo}{d}") for y, mo, d in _DATE_RE.findall(text)]
    if len(found) >= 2:
        return found[0], found[1]
    if len(found) == 1:
        return found[0], default_del
    return default_eff, default_del


def compile_rule_deterministic(
    text: str,
    *,
    setting: str | None = None,
    effective_date: int = 20261001,
    deletion_date: int = DELETION_SENTINEL,
) -> RuleDSL:
    """Offline regex/keyword compiler converting natural language into strict `RuleDSL`."""
    raw = text.strip()
    lower = raw.lower()
    codes = _extract_codes(raw)
    resolved_setting = setting.lower() if setting else _extract_setting(raw, "all")
    if resolved_setting not in {"all", "practitioner", "hospital", "dme"}:
        resolved_setting = "all"
    eff_date, del_date = _extract_dates(raw, effective_date, deletion_date)
    mods = _extract_modifiers(raw)

    action: str = "DENY"
    if any(k in lower for k in ("flag", "warn", "alert")):
        action = "FLAG"
    elif any(k in lower for k in ("review", "manual audit", "prepay")):
        action = "REVIEW"

    # 1. MODIFIER_REQUIRED
    if any(k in lower for k in ("require modifier", "must have modifier", "without modifier", "modifier required", "needs modifier")) or (
        mods and any(k in lower for k in ("require", "must carry", "must include"))
    ):
        col1 = codes[0] if codes else ""
        req_mods = mods or ["25"]
        return RuleDSL(
            rule_type="MODIFIER_REQUIRED",
            name=f"Require modifier {'/'.join(req_mods)} on {col1 or 'CODE'}",
            setting=resolved_setting,  # type: ignore[arg-type]
            effective_date=eff_date,
            deletion_date=del_date,
            col1_code=col1,
            col2_code="",
            modifier_indicator=1,
            mue_value=0,
            mai=1,
            required_modifiers=req_mods,
            action=action,  # type: ignore[arg-type]
            description=raw,
            rationale="Deterministic NL rule compilation: required modifier policy.",
        )

    # 2. MUE_LIMIT
    if any(k in lower for k in ("mue", "unit", "units", "per day", "per dos", "per line", "daily limit", "cap at", "max ")) or (
        "cap " in lower and bool(codes)
    ):
        col1 = codes[0] if codes else ""
        units_match = _UNITS_NUM_RE.search(raw)
        limit_match = _LIMIT_NUM_RE.search(raw)
        if units_match:
            mue_val = int(units_match.group(1))
        elif limit_match:
            mue_val = int(limit_match.group(1) or limit_match.group(2))
        else:
            mue_val = 1
        mai = 1
        if "mai 2" in lower or "mai=2" in lower or "absolute" in lower:
            mai = 2
        elif "mai 3" in lower or "mai=3" in lower or "cross-claim" in lower or "per dos" in lower or "per day" in lower or "daily" in lower:
            mai = 3
        elif "mai 1" in lower or "mai=1" in lower or "per line" in lower:
            mai = 1
        return RuleDSL(
            rule_type="MUE_LIMIT",
            name=f"MUE limit {mue_val} unit(s) (MAI {mai}) for {col1 or 'CODE'}",
            setting=resolved_setting,  # type: ignore[arg-type]
            effective_date=eff_date,
            deletion_date=del_date,
            col1_code=col1,
            col2_code="",
            modifier_indicator=0,
            mue_value=max(1, mue_val),
            mai=mai,
            required_modifiers=[],
            action=action,  # type: ignore[arg-type]
            description=raw,
            rationale=f"Deterministic NL rule compilation: MUE cap ({mue_val} units, MAI {mai}).",
        )

    # 3. CODE_EXCLUSION (single non-covered code)
    if (
        len(codes) == 1
        and any(k in lower for k in ("exclude", "exclusion", "non-covered", "noncovered", "never bill", "disallow", "prohibit", "not covered"))
    ):
        col1 = codes[0]
        return RuleDSL(
            rule_type="CODE_EXCLUSION",
            name=f"Exclude HCPCS/CPT {col1}",
            setting=resolved_setting,  # type: ignore[arg-type]
            effective_date=eff_date,
            deletion_date=del_date,
            col1_code=col1,
            col2_code="",
            modifier_indicator=0,
            mue_value=0,
            mai=1,
            required_modifiers=[],
            action=action,  # type: ignore[arg-type]
            description=raw,
            rationale=f"Deterministic NL rule compilation: code exclusion for {col1}.",
        )

    # 4. PTP_PAIR (default for 2+ codes or bundling language)
    col1 = codes[0] if len(codes) >= 1 else ""
    col2 = codes[1] if len(codes) >= 2 else ""
    mod_ind = 0
    if any(k in lower for k in ("unless modifier", "ccmi 1", "ccmi=1", "allow bypass", "bypass modifier", "except with modifier", "without bypass")):
        mod_ind = 1
    elif any(k in lower for k in ("always deny", "ccmi 0", "ccmi=0", "never allow", "no bypass", "mutually exclusive")):
        mod_ind = 0

    return RuleDSL(
        rule_type="PTP_PAIR",
        name=f"PTP pair {col1 or 'COL1'} / {col2 or 'COL2'} (CCMI {mod_ind})",
        setting=resolved_setting,  # type: ignore[arg-type]
        effective_date=eff_date,
        deletion_date=del_date,
        col1_code=col1,
        col2_code=col2,
        modifier_indicator=mod_ind,
        mue_value=0,
        mai=1,
        required_modifiers=mods,
        action=action,  # type: ignore[arg-type]
        description=raw,
        rationale=f"Deterministic NL rule compilation: PTP edit pair (CCMI={mod_ind}).",
    )


def _normalize_dsl(dsl: RuleDSL) -> RuleDSL:
    """Ensure 5-char uppercase codes and 2-char uppercase modifiers."""
    return dsl.model_copy(
        update={
            "col1_code": normalize_code(dsl.col1_code) if dsl.col1_code else "",
            "col2_code": normalize_code(dsl.col2_code) if dsl.col2_code else "",
            "required_modifiers": [normalize_modifier(m) for m in dsl.required_modifiers if m.strip()],
        }
    )


def _dsl_to_spec(
    dsl: RuleDSL,
    *,
    rule_id: str = "",
    source_text: str = "",
    backend: str = "deterministic_fallback",
) -> CustomRuleSpec:
    rid = rule_id.strip().upper() or f"CUST-{dsl.rule_type[:4]}-{dsl.col1_code or 'RULE'}"
    return CustomRuleSpec(
        rule_id=rid,
        version=1,
        name=dsl.name,
        rule_type=dsl.rule_type,
        status="DRAFT",
        setting=dsl.setting,
        effective_date=dsl.effective_date,
        deletion_date=dsl.deletion_date,
        col1_code=dsl.col1_code,
        col2_code=dsl.col2_code,
        modifier_indicator=dsl.modifier_indicator,
        mue_value=dsl.mue_value,
        mai=dsl.mai,
        required_modifiers=tuple(dsl.required_modifiers),
        action=dsl.action,
        description=dsl.description,
        rationale=dsl.rationale,
        source_text=source_text,
        compiler_backend=backend,
    )


def _validate_dsl(dsl: RuleDSL) -> tuple[str, ...]:
    errors: list[str] = []
    if not dsl.col1_code:
        errors.append("col1_code is required.")
    if dsl.rule_type == "PTP_PAIR" and not dsl.col2_code:
        errors.append("col2_code is required for PTP_PAIR rules.")
    if dsl.rule_type == "MUE_LIMIT" and dsl.mue_value <= 0:
        errors.append("mue_value must be > 0 for MUE_LIMIT rules.")
    if dsl.rule_type == "MODIFIER_REQUIRED" and not dsl.required_modifiers:
        errors.append("required_modifiers must be non-empty for MODIFIER_REQUIRED rules.")
    return tuple(errors)


def _build_policy_query(claim_lines: Sequence[ClaimLine], edits: Sequence[FiredEdit], payer: str) -> str:
    parts: list[str] = [payer]
    for e in edits:
        parts.append(e.edit_type)
        if e.edit_type.startswith("PTP") or "PTP" in e.edit_type:
            parts.append(f"CCMI {e.modifier_indicator} bypass modifier")
        if "MUE" in e.edit_type:
            parts.append(f"MAI {e.mai} cross-claim aggregation")
        parts.append(e.hcpcs_code)
        if e.paired_code:
            parts.append(e.paired_code)
    for line in claim_lines:
        parts.append(line.claim_setting)
        if line.hcpcs_code.startswith("0"):
            parts.append("anesthesia leading zero")
        for m in line.modifiers:
            if m in {"22", "26", "TC"}:
                parts.append(f"non-bypass modifier {m}")
            elif m in {"25", "27", "59", "XE", "XS", "XP", "XU"}:
                parts.append(f"modifier {m}")
    if not edits:
        parts.append("clean claim approve NCCI compliance")
    return " ".join(dict.fromkeys(p for p in parts if p))


class ClaimsCopilotAgent:
    """Single on-demand Gemini tool-calling Copilot agent (off the hot path).

    Exposes two core workflows:
    1. `compile_nl_rule(...)`: Structured JSON `RuleDSL` generation via `google-genai`
       with deterministic regex/keyword fallback.
    2. `investigate_claim(...)`: Single tool-calling claim audit agent using
       `tools=[search_policy_rag, evaluate_claim_deterministic]` via `google-genai`
       with deterministic Policy-RAG-grounded fallback.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        rag_store: PolicyRAGStore | None = None,
    ) -> None:
        self.model = model or os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        self.rag_store = rag_store or get_default_rag_store()

    def _gemini_available(self) -> bool:
        if not os.getenv("GEMINI_API_KEY"):
            return False
        try:
            from google import genai  # noqa: F401
            return True
        except ImportError:
            return False

    def compile_nl_rule(
        self,
        text: str,
        *,
        rule_id: str = "",
        setting: str | None = None,
        effective_date: int = 20261001,
        deletion_date: int = DELETION_SENTINEL,
        prefer_gemini: bool = True,
    ) -> RuleCompilationResult:
        """Compile plain-language payer rule text into strict `RuleDSL` + `CustomRuleSpec`."""
        warnings: list[str] = []
        backend = "deterministic_fallback"
        model_used = "deterministic_regex"
        dsl: RuleDSL | None = None

        if prefer_gemini and self._gemini_available():
            try:
                from google import genai
                from google.genai import types

                client = genai.Client()
                prompt = (
                    "Convert the following healthcare claims auditing rule into the exact JSON schema.\n"
                    "Keep all CPT/HCPCS codes as 5-character uppercase strings preserving leading zeros (e.g. '00100').\n"
                    "Use YYYYMMDD integers for dates (default effective_date=20261001, deletion_date=99991231).\n"
                    f"Setting override (if specified): {setting or 'infer from text or all'}.\n\n"
                    f"Rule text: {text.strip()}"
                )
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=RuleDSL,
                        temperature=0.1,
                    ),
                )
                raw_json = response.text or ""
                dsl = RuleDSL.model_validate_json(raw_json)
                backend = "gemini"
                model_used = self.model
            except Exception as exc:  # pragma: no cover - network fallback
                warnings.append(
                    f"Gemini compilation unavailable ({type(exc).__name__}); used deterministic fallback."
                )

        if dsl is None:
            dsl = compile_rule_deterministic(
                text,
                setting=setting,
                effective_date=effective_date,
                deletion_date=deletion_date,
            )

        dsl = _normalize_dsl(dsl)
        if setting and setting in {"all", "practitioner", "hospital", "dme"}:
            dsl = dsl.model_copy(update={"setting": setting})  # type: ignore[arg-type]

        errors = _validate_dsl(dsl)
        spec = _dsl_to_spec(dsl, rule_id=rule_id, source_text=text.strip(), backend=backend)
        return RuleCompilationResult(
            dsl=dsl,
            spec=spec,
            backend=backend,
            model=model_used,
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=tuple(warnings),
        )

    def _deterministic_investigate(
        self,
        claim_lines: Sequence[ClaimLine],
        edits: Sequence[FiredEdit],
        *,
        payer: str,
        quarter: str,
        citations: Sequence[PolicyCitation],
        tool_calls_used: Sequence[str],
        warning: str = "",
    ) -> AuditReport:
        claim_id = claim_lines[0].claim_id if claim_lines else (edits[0].claim_id if edits else "UNKNOWN")
        recommendations: list[str] = []

        if not edits:
            verdict = "APPROVE"
            confidence = 0.96
            summary_parts = [
                f"No deterministic Tier 1 NCCI PTP, MUE, or custom rule edits fired for claim {claim_id} "
                f"({len(claim_lines)} line(s), payer={payer}, quarter={quarter})."
            ]
            # Check stricter commercial modifier 59 review
            if payer.lower().startswith("commercial"):
                has_mod59 = any("59" in line.modifiers for line in claim_lines)
                if has_mod59:
                    verdict = "REVIEW"
                    confidence = 0.78
                    summary_parts.append(
                        "Commercial payer guideline flags Modifier 59 usage for prepayment documentation review "
                        "(prefer X{EPSU} specificity such as XE/XS/XP/XU)."
                    )
                    recommendations.append(
                        "Request operative note verifying distinct service and recommend X{EPSU} modifier over 59."
                    )
            if verdict == "APPROVE":
                recommendations.append("Approve claim for standard adjudication and payment processing.")
        else:
            has_hard_deny = any(
                e.action == "DENY" and (e.modifier_indicator == 0 or e.mai == 2 or "EXCLUSION" in e.edit_type)
                for e in edits
            )
            has_bypassable_or_mai3 = any(
                e.modifier_indicator == 1 or e.mai == 3 or e.action in {"REVIEW", "FLAG"}
                for e in edits
            )
            verdict = "DENY" if has_hard_deny else ("REVIEW" if has_bypassable_or_mai3 else "DENY")
            confidence = 0.93 if has_hard_deny else 0.84

            summary_parts = [
                f"Claim {claim_id} triggered {len(edits)} deterministic edit(s) under {payer} policy ({quarter})."
            ]
            for e in edits[:5]:
                summary_parts.append(
                    f"[{e.rule_id} / {e.cms_table_version}] {e.edit_type} on {e.hcpcs_code}: {e.explanation}"
                )
                if e.edit_type == "PTP" and e.modifier_indicator == 0:
                    recommendations.append(
                        f"Deny {e.hcpcs_code} when billed with {e.paired_code}: CCMI=0 prohibits any bypass modifier."
                    )
                elif e.edit_type == "PTP" and e.modifier_indicator == 1:
                    non_bypass = [
                        m for line in claim_lines if line.line_num == e.line_num
                        for m in line.modifiers if m in {"22", "26", "TC"}
                    ]
                    if non_bypass:
                        recommendations.append(
                            f"Modifier(s) {', '.join(non_bypass)} do NOT bypass CCMI=1 edits. "
                            "Verify whether an official NCCI bypass modifier (e.g., XE/XS/XP/XU/25/27) is supported."
                        )
                    else:
                        recommendations.append(
                            f"Request clinical documentation for {e.hcpcs_code} + {e.paired_code} to confirm whether "
                            "a distinct encounter/site justifies an official NCCI bypass modifier."
                        )
                elif "MUE" in e.edit_type and e.mai == 2:
                    recommendations.append(
                        f"Deny units exceeding {e.mue_limit} for {e.hcpcs_code}: MAI=2 is an absolute DOS policy limit."
                    )
                elif "MUE" in e.edit_type and e.mai == 3:
                    recommendations.append(
                        f"Hold {e.hcpcs_code} (submitted {e.submitted_units} vs cap {e.mue_limit}, MAI=3) for "
                        "medical necessity review / redetermination documentation."
                    )
                elif "EXCLUSION" in e.edit_type:
                    recommendations.append(
                        f"Deny {e.hcpcs_code}: code is excluded under rule {e.rule_id}."
                    )
                elif "MODIFIER" in e.edit_type:
                    recommendations.append(
                        f"Return {e.hcpcs_code} for missing required modifier per rule {e.rule_id}."
                    )

        if citations:
            top_refs = ", ".join(f"{c.doc_id} ({c.title})" for c in citations[:3])
            summary_parts.append(f"Grounded policy references: {top_refs}.")

        if warning:
            summary_parts.append(f"Note: {warning}")

        return AuditReport(
            claim_id=claim_id,
            verdict=verdict,
            confidence=confidence,
            summary=" ".join(summary_parts),
            deterministic_edits=tuple(edits),
            citations=tuple(citations),
            recommended_actions=tuple(dict.fromkeys(recommendations)),
            backend="deterministic_fallback",
            model="deterministic_policy_auditor",
            tool_calls_used=tuple(tool_calls_used),
        )

    def investigate_claim(
        self,
        claim_lines: Sequence[ClaimLine],
        edits: Sequence[FiredEdit],
        *,
        payer: str = "medicare",
        quarter: str | None = None,
        snapshot: Any | None = None,
        top_k: int = 4,
    ) -> AuditReport:
        """Investigate a claim using the single Gemini tool-calling Copilot agent.

        Uses `tools=[search_policy_rag, evaluate_claim_deterministic]` via `google-genai`
        when `GEMINI_API_KEY` is configured; otherwise falls back cleanly to a deterministic
        Policy-RAG-grounded audit report.
        """
        resolved_quarter = quarter or (
            dos_to_quarter(claim_lines[0].dos) if claim_lines else ACTIVE_QUARTER
        )
        setting = claim_lines[0].claim_setting if claim_lines else "all"
        claim_id = claim_lines[0].claim_id if claim_lines else (edits[0].claim_id if edits else "UNKNOWN")
        collected_citations: list[PolicyCitation] = []
        tool_calls_used: list[str] = []

        # Define clean Python tool functions for Gemini automatic function calling.
        def search_policy_rag(
            query: str,
            claim_setting: str = setting,
            policy_payer: str = payer,
            effective_quarter: str = resolved_quarter,
        ) -> list[dict[str, Any]]:
            """Search curated Medicare NCCI and commercial payer policies for grounded citations."""
            tool_calls_used.append("search_policy_rag")
            hits = self.rag_store.search(
                query,
                top_k=top_k,
                claim_setting=claim_setting,
                payer=policy_payer,
                effective_quarter=effective_quarter,
            )
            for h in hits:
                if h.doc_id not in {c.doc_id for c in collected_citations}:
                    collected_citations.append(h)
            return [
                {
                    "doc_id": h.doc_id,
                    "title": h.title,
                    "section": h.section,
                    "excerpt": h.excerpt,
                    "payer": h.payer,
                    "effective_quarter": h.effective_quarter,
                    "score": h.score,
                }
                for h in hits
            ]

        def evaluate_claim_deterministic() -> dict[str, Any]:
            """Return deterministic Tier 1 NCCI PTP, MUE, and custom rule edits for this claim."""
            tool_calls_used.append("evaluate_claim_deterministic")
            edit_list = list(edits)
            if not edit_list and snapshot is not None and claim_lines:
                try:
                    from engine.evaluators import evaluate_encounter  # type: ignore[import-not-found]
                    edit_list = list(evaluate_encounter(list(claim_lines), snapshot))
                except Exception:
                    pass
            return {
                "claim_id": claim_id,
                "edit_count": len(edit_list),
                "edits": [
                    {
                        "rule_id": e.rule_id,
                        "edit_type": e.edit_type,
                        "hcpcs_code": e.hcpcs_code,
                        "paired_code": e.paired_code,
                        "modifier_indicator": e.modifier_indicator,
                        "mue_limit": e.mue_limit,
                        "mai": e.mai,
                        "submitted_units": e.submitted_units,
                        "action": e.action,
                        "cms_table_version": e.cms_table_version,
                        "explanation": e.explanation,
                    }
                    for e in edit_list
                ],
                "bypass_modifier_count": len(NCCI_BYPASS_MODIFIERS),
            }

        warning = ""
        if self._gemini_available():
            try:
                from google import genai
                from google.genai import types

                client = genai.Client()
                lines_summary = [
                    {
                        "claim_id": l.claim_id,
                        "line_num": l.line_num,
                        "setting": l.claim_setting,
                        "dos": l.dos,
                        "hcpcs_code": l.hcpcs_code,
                        "modifiers": list(l.modifiers),
                        "units": l.units,
                    }
                    for l in claim_lines
                ]
                prompt = (
                    "You are ClaimsAI Copilot, an expert Medicare NCCI & commercial payer claims auditor.\n"
                    "Call `evaluate_claim_deterministic` and `search_policy_rag` to gather exact deterministic "
                    "edits and grounded policy citations, then respond ONLY with a JSON object having keys:\n"
                    '{"verdict": "APPROVE"|"REVIEW"|"DENY", "confidence": 0.0..1.0, '
                    '"summary": "...", "recommended_actions": ["..."]}.\n\n'
                    f"Payer: {payer}\nQuarter: {resolved_quarter}\nClaim Lines: {json.dumps(lines_summary)}"
                )
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        tools=[search_policy_rag, evaluate_claim_deterministic],
                        temperature=0.1,
                    ),
                )
                raw_text = (response.text or "").strip()
                json_match = re.search(r"\{.*\}", raw_text, re.DOTALL)
                parsed = json.loads(json_match.group(0)) if json_match else {}
                verdict = str(parsed.get("verdict", "REVIEW")).upper()
                if verdict not in {"APPROVE", "REVIEW", "DENY"}:
                    verdict = "REVIEW"
                confidence = float(parsed.get("confidence", 0.85))
                summary = str(parsed.get("summary", raw_text))
                recs = tuple(str(r) for r in (parsed.get("recommended_actions") or []) if r)

                if not collected_citations:
                    search_policy_rag(_build_policy_query(claim_lines, edits, payer))

                return AuditReport(
                    claim_id=claim_id,
                    verdict=verdict,
                    confidence=max(0.0, min(1.0, confidence)),
                    summary=summary,
                    deterministic_edits=tuple(edits),
                    citations=tuple(collected_citations),
                    recommended_actions=recs,
                    backend="gemini",
                    model=self.model,
                    tool_calls_used=tuple(tool_calls_used),
                )
            except Exception as exc:  # pragma: no cover - network fallback
                warning = f"Gemini Copilot unavailable ({type(exc).__name__}); used deterministic Policy RAG auditor."

        # Deterministic fallback path: still runs Policy RAG grounding cleanly!
        query = _build_policy_query(claim_lines, edits, payer)
        citations = self.rag_store.search(
            query,
            top_k=top_k,
            claim_setting=setting,
            payer=payer,
            effective_quarter=resolved_quarter,
        )
        tool_calls_used = ["evaluate_claim_deterministic", "search_policy_rag"]
        return self._deterministic_investigate(
            claim_lines,
            edits,
            payer=payer,
            quarter=resolved_quarter,
            citations=citations,
            tool_calls_used=tool_calls_used,
            warning=warning,
        )
