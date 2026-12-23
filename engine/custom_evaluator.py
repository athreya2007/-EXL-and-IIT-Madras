"""Single-pass evaluator for compiled CustomRuleSpec rules.

Supports:
- PTP_PAIR (CCMI 0/1/9 with effective/deletion date checks)
- MUE_LIMIT (MAI 1 per-line, MAI 2/3 per beneficiary/provider/code/DOS aggregation)
- MODIFIER_REQUIRED (target code must carry at least one required modifier)
- CODE_EXCLUSION (target code is excluded/denied during effective window)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from contracts.schemas import ClaimLine, CustomRuleSpec, FiredEdit, normalize_code, normalize_modifier
from engine.explainer import (
    build_custom_exclusion_edit,
    build_custom_modifier_edit,
    build_custom_mue_edit,
    build_custom_ptp_edit,
)
from engine.models import has_bypass_modifier


@dataclass(frozen=True, slots=True)
class CompiledCustomRules:
    """Immutable compiled lookup structures for active custom rules."""

    total_active: int = 0
    ptp_by_setting: dict[str, dict[tuple[str, str], tuple[CustomRuleSpec, ...]]] = field(
        default_factory=dict
    )
    mue_by_setting: dict[str, dict[str, tuple[CustomRuleSpec, ...]]] = field(
        default_factory=dict
    )
    mod_req_by_setting: dict[str, dict[str, tuple[CustomRuleSpec, ...]]] = field(
        default_factory=dict
    )
    excl_by_setting: dict[str, dict[str, tuple[CustomRuleSpec, ...]]] = field(
        default_factory=dict
    )


EMPTY_CUSTOM_RULES = CompiledCustomRules()


def compile_custom_rules(rules: Sequence[CustomRuleSpec]) -> CompiledCustomRules:
    """Compile active CustomRuleSpec entries into O(1) immutable lookup dicts."""
    ptp_tmp: dict[str, dict[tuple[str, str], list[CustomRuleSpec]]] = {}
    mue_tmp: dict[str, dict[str, list[CustomRuleSpec]]] = {}
    mod_tmp: dict[str, dict[str, list[CustomRuleSpec]]] = {}
    excl_tmp: dict[str, dict[str, list[CustomRuleSpec]]] = {}
    total_active = 0

    for rule in rules:
        if rule.status.upper() != "ACTIVE":
            continue
        total_active += 1
        setting = rule.setting.strip().lower() or "all"
        rtype = rule.rule_type.strip().upper()

        if rtype == "PTP_PAIR":
            c1 = normalize_code(rule.col1_code)
            c2 = normalize_code(rule.col2_code)
            if not c1 or not c2:
                continue
            bucket = ptp_tmp.setdefault(setting, {})
            bucket.setdefault((c1, c2), []).append(rule)
        elif rtype == "MUE_LIMIT":
            code = normalize_code(rule.col1_code or rule.col2_code)
            if not code:
                continue
            bucket = mue_tmp.setdefault(setting, {})
            bucket.setdefault(code, []).append(rule)
        elif rtype == "MODIFIER_REQUIRED":
            code = normalize_code(rule.col1_code or rule.col2_code)
            if not code:
                continue
            normalized_mods = tuple(normalize_modifier(m) for m in rule.required_modifiers if m)
            if normalized_mods != rule.required_modifiers:
                rule = CustomRuleSpec(
                    rule_id=rule.rule_id,
                    version=rule.version,
                    name=rule.name,
                    rule_type=rule.rule_type,
                    status=rule.status,
                    setting=setting,
                    effective_date=rule.effective_date,
                    deletion_date=rule.deletion_date,
                    col1_code=code,
                    col2_code=rule.col2_code,
                    modifier_indicator=rule.modifier_indicator,
                    mue_value=rule.mue_value,
                    mai=rule.mai,
                    required_modifiers=normalized_mods,
                    action=rule.action,
                    description=rule.description,
                    rationale=rule.rationale,
                    source_text=rule.source_text,
                    compiler_backend=rule.compiler_backend,
                )
            bucket = mod_tmp.setdefault(setting, {})
            bucket.setdefault(code, []).append(rule)
        elif rtype == "CODE_EXCLUSION":
            code = normalize_code(rule.col1_code or rule.col2_code)
            if not code:
                continue
            bucket = excl_tmp.setdefault(setting, {})
            bucket.setdefault(code, []).append(rule)

    return CompiledCustomRules(
        total_active=total_active,
        ptp_by_setting={
            s: {k: tuple(v) for k, v in d.items()} for s, d in ptp_tmp.items()
        },
        mue_by_setting={
            s: {k: tuple(v) for k, v in d.items()} for s, d in mue_tmp.items()
        },
        mod_req_by_setting={
            s: {k: tuple(v) for k, v in d.items()} for s, d in mod_tmp.items()
        },
        excl_by_setting={
            s: {k: tuple(v) for k, v in d.items()} for s, d in excl_tmp.items()
        },
    )


def evaluate_custom_encounter(
    lines: Sequence[ClaimLine],
    compiled: CompiledCustomRules,
    quarter: str,
    out: list[FiredEdit],
) -> int:
    """Evaluate all compiled custom rules against a single (beneficiary_id, dos) encounter."""
    if not lines or compiled.total_active == 0:
        return 0

    fired = 0
    append = out.append

    has_mue = bool(compiled.mue_by_setting)
    has_mod = bool(compiled.mod_req_by_setting)
    has_excl = bool(compiled.excl_by_setting)
    mue_agg: dict[tuple[str, str, str, str, int], list[object]] | None = None

    if has_mue or has_mod or has_excl:
        excl_all = compiled.excl_by_setting.get("all")
        mod_all = compiled.mod_req_by_setting.get("all")
        mue_all = compiled.mue_by_setting.get("all")

        for line in lines:
            code = line.hcpcs_code
            dos = line.dos
            setting = line.claim_setting

            if has_excl:
                for table in (excl_all, compiled.excl_by_setting.get(setting)):
                    if not table:
                        continue
                    rules = table.get(code)
                    if not rules:
                        continue
                    for rule in rules:
                        if rule.effective_date <= dos <= rule.deletion_date:
                            append(build_custom_exclusion_edit(rule, line, quarter))
                            fired += 1

            if has_mod:
                for table in (mod_all, compiled.mod_req_by_setting.get(setting)):
                    if not table:
                        continue
                    rules = table.get(code)
                    if not rules:
                        continue
                    mods = line.modifiers
                    for rule in rules:
                        if rule.effective_date <= dos <= rule.deletion_date:
                            req = rule.required_modifiers
                            if req and not any(m in req for m in mods):
                                append(build_custom_modifier_edit(rule, line, quarter))
                                fired += 1

            if has_mue:
                for table in (mue_all, compiled.mue_by_setting.get(setting)):
                    if not table:
                        continue
                    rules = table.get(code)
                    if not rules:
                        continue
                    for rule in rules:
                        if not (rule.effective_date <= dos <= rule.deletion_date):
                            continue
                        if rule.mai == 1:
                            if line.units > rule.mue_value:
                                append(
                                    build_custom_mue_edit(
                                        rule, line, quarter, line.units, claim_count=1
                                    )
                                )
                                fired += 1
                        else:
                            if mue_agg is None:
                                mue_agg = {}
                            key = (
                                rule.rule_id,
                                line.beneficiary_id,
                                line.provider_id,
                                code,
                                dos,
                            )
                            bucket = mue_agg.get(key)
                            if bucket is None:
                                mue_agg[key] = [line.units, line, rule, {line.claim_id}]
                            else:
                                bucket[0] = int(bucket[0]) + line.units  # type: ignore[arg-type]
                                bucket[1] = line
                                bucket[3].add(line.claim_id)  # type: ignore[union-attr]

    if mue_agg is not None:
        for bucket in mue_agg.values():
            total_units = int(bucket[0])  # type: ignore[arg-type]
            rule = bucket[2]  # type: ignore[assignment]
            if total_units > rule.mue_value:  # type: ignore[attr-defined]
                last_line = bucket[1]  # type: ignore[assignment]
                claims_seen = bucket[3]
                append(
                    build_custom_mue_edit(
                        rule,  # type: ignore[arg-type]
                        last_line,  # type: ignore[arg-type]
                        quarter,
                        total_units,
                        claim_count=len(claims_seen),  # type: ignore[arg-type]
                    )
                )
                fired += 1

    if compiled.ptp_by_setting and len(lines) >= 2:
        ptp_all = compiled.ptp_by_setting.get("all")
        seen_col1: dict[str, ClaimLine] = {}
        for line in lines:
            if line.hcpcs_code not in seen_col1:
                seen_col1[line.hcpcs_code] = line

        for col1_code, col1_line in seen_col1.items():
            for col2_line in lines:
                if col2_line is col1_line:
                    continue
                setting = col2_line.claim_setting
                pair = (col1_code, col2_line.hcpcs_code)
                dos = col2_line.dos
                for table in (ptp_all, compiled.ptp_by_setting.get(setting)):
                    if not table:
                        continue
                    rules = table.get(pair)
                    if not rules:
                        continue
                    if col1_line.claim_setting != setting and table is not ptp_all:
                        continue
                    for rule in rules:
                        if not (rule.effective_date <= dos <= rule.deletion_date):
                            continue
                        mi = rule.modifier_indicator
                        if mi == 9:
                            continue
                        if mi == 0 or (
                            mi == 1
                            and not (
                                has_bypass_modifier(col2_line.modifiers)
                                or has_bypass_modifier(col1_line.modifiers)
                            )
                        ):
                            append(build_custom_ptp_edit(rule, col1_line, col2_line, quarter))
                            fired += 1

    return fired
