"""Shadow dry-run rule simulator on a historical claim slice.

Compares baseline edits (current active rules) against shadow edits (active rules
plus/replacing the candidate rule) on a slice of ``ClaimLine`` records or a Polars
Parquet dataset, computing before/after counts, delta %, top affected CPT/HCPCS codes,
and sample newly-fired / suppressed edits.
"""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

import polars as pl

from contracts.schemas import (
    NCCI_BYPASS_MODIFIERS,
    ClaimLine,
    CustomRuleSpec,
    FiredEdit,
    SimulationReport,
    SimulationSample,
    dos_to_quarter,
    normalize_code,
    normalize_modifier,
)
from rules.dsl import RuleDSL


def _load_claim_lines_from_parquet(parquet_path: str | Path, max_lines: int = 50_000) -> list[ClaimLine]:
    path = Path(parquet_path)
    if not path.exists():
        return []
    df = pl.read_parquet(str(path))
    if max_lines > 0 and df.height > max_lines:
        df = df.head(max_lines)

    lines: list[ClaimLine] = []
    for row in df.iter_rows(named=True):
        raw_mods = row.get("modifiers")
        if raw_mods is None:
            mods: tuple[str, ...] = ()
        elif isinstance(raw_mods, str):
            mods = tuple(normalize_modifier(m) for m in raw_mods.split(",") if m.strip())
        else:
            mods = tuple(normalize_modifier(m) for m in raw_mods if str(m).strip())

        lines.append(
            ClaimLine(
                claim_id=str(row.get("claim_id", "")),
                line_num=int(row.get("line_num", 1)),
                beneficiary_id=str(row.get("beneficiary_id", "")),
                provider_id=str(row.get("provider_id", "")),
                claim_setting=str(row.get("claim_setting", "practitioner")).lower(),
                dos=int(row.get("dos", 20261001)),
                hcpcs_code=normalize_code(str(row.get("hcpcs_code", ""))),
                modifiers=mods,
                units=int(row.get("units", 1)),
            )
        )
    return lines


def _setting_matches(rule_setting: str, claim_setting: str) -> bool:
    rs = (rule_setting or "all").lower()
    return rs == "all" or rs == (claim_setting or "").lower()


def _evaluate_custom_rules_on_lines(
    lines: Sequence[ClaimLine],
    rules: Sequence[CustomRuleSpec],
) -> list[FiredEdit]:
    if not lines or not rules:
        return []

    ptp_rules: dict[tuple[str, str], list[CustomRuleSpec]] = defaultdict(list)
    mue_rules: dict[str, list[CustomRuleSpec]] = defaultdict(list)
    mod_rules: dict[str, list[CustomRuleSpec]] = defaultdict(list)
    excl_rules: dict[str, list[CustomRuleSpec]] = defaultdict(list)

    for r in rules:
        if r.rule_type == "PTP_PAIR":
            ptp_rules[(r.col1_code, r.col2_code)].append(r)
        elif r.rule_type == "MUE_LIMIT":
            mue_rules[r.col1_code].append(r)
        elif r.rule_type == "MODIFIER_REQUIRED":
            mod_rules[r.col1_code].append(r)
        elif r.rule_type == "CODE_EXCLUSION":
            excl_rules[r.col1_code].append(r)

    encounters: dict[tuple[str, int], list[ClaimLine]] = defaultdict(list)
    mue_dos_totals: dict[tuple[str, str, str, int], int] = defaultdict(int)

    for ln in lines:
        encounters[(ln.beneficiary_id, ln.dos)].append(ln)
        if ln.hcpcs_code in mue_rules:
            mue_dos_totals[(ln.beneficiary_id, ln.provider_id, ln.hcpcs_code, ln.dos)] += ln.units

    fired: list[FiredEdit] = []

    for (_bene, _dos), enc_lines in encounters.items():
        codes_in_enc = {ln.hcpcs_code for ln in enc_lines}
        for ln in enc_lines:
            quarter = dos_to_quarter(ln.dos)
            mod_set = set(ln.modifiers)

            if ptp_rules:
                for col1 in codes_in_enc:
                    pair_rules = ptp_rules.get((col1, ln.hcpcs_code))
                    if not pair_rules:
                        continue
                    for r in pair_rules:
                        if not _setting_matches(r.setting, ln.claim_setting):
                            continue
                        if not (r.effective_date <= ln.dos <= r.deletion_date):
                            continue
                        if r.modifier_indicator == 9:
                            continue
                        if r.modifier_indicator == 1 and (mod_set & NCCI_BYPASS_MODIFIERS):
                            continue
                        fired.append(
                            FiredEdit(
                                claim_id=ln.claim_id,
                                line_num=ln.line_num,
                                beneficiary_id=ln.beneficiary_id,
                                provider_id=ln.provider_id,
                                claim_setting=ln.claim_setting,
                                dos=ln.dos,
                                quarter=quarter,
                                hcpcs_code=ln.hcpcs_code,
                                edit_type="CUSTOM_PTP_PAIR",
                                rule_id=r.rule_id,
                                cms_table_version=f"CUSTOM_V{r.version}",
                                action=r.action,
                                severity="ERROR" if r.action == "DENY" else "WARNING",
                                explanation=(
                                    f"Custom PTP rule {r.rule_id}: {ln.hcpcs_code} bundled into {col1} "
                                    f"(CCMI={r.modifier_indicator}, DOS={ln.dos})."
                                ),
                                paired_code=col1,
                                modifier_indicator=r.modifier_indicator,
                                submitted_units=ln.units,
                            )
                        )

            if ln.hcpcs_code in mue_rules:
                for r in mue_rules[ln.hcpcs_code]:
                    if not _setting_matches(r.setting, ln.claim_setting):
                        continue
                    if not (r.effective_date <= ln.dos <= r.deletion_date):
                        continue
                    checked_units = (
                        ln.units
                        if r.mai == 1
                        else mue_dos_totals[(ln.beneficiary_id, ln.provider_id, ln.hcpcs_code, ln.dos)]
                    )
                    if checked_units > r.mue_value:
                        fired.append(
                            FiredEdit(
                                claim_id=ln.claim_id,
                                line_num=ln.line_num,
                                beneficiary_id=ln.beneficiary_id,
                                provider_id=ln.provider_id,
                                claim_setting=ln.claim_setting,
                                dos=ln.dos,
                                quarter=quarter,
                                hcpcs_code=ln.hcpcs_code,
                                edit_type="CUSTOM_MUE_LIMIT",
                                rule_id=r.rule_id,
                                cms_table_version=f"CUSTOM_V{r.version}",
                                action=r.action,
                                severity="ERROR" if r.action == "DENY" else "WARNING",
                                explanation=(
                                    f"Custom MUE rule {r.rule_id}: {ln.hcpcs_code} submitted {checked_units} "
                                    f"units exceeds limit {r.mue_value} (MAI {r.mai}, DOS={ln.dos})."
                                ),
                                mue_limit=r.mue_value,
                                mai=r.mai,
                                submitted_units=checked_units,
                            )
                        )

            if ln.hcpcs_code in mod_rules:
                for r in mod_rules[ln.hcpcs_code]:
                    if not _setting_matches(r.setting, ln.claim_setting):
                        continue
                    if not (r.effective_date <= ln.dos <= r.deletion_date):
                        continue
                    req = set(r.required_modifiers)
                    if req and not (mod_set & req):
                        fired.append(
                            FiredEdit(
                                claim_id=ln.claim_id,
                                line_num=ln.line_num,
                                beneficiary_id=ln.beneficiary_id,
                                provider_id=ln.provider_id,
                                claim_setting=ln.claim_setting,
                                dos=ln.dos,
                                quarter=quarter,
                                hcpcs_code=ln.hcpcs_code,
                                edit_type="CUSTOM_MODIFIER_REQUIRED",
                                rule_id=r.rule_id,
                                cms_table_version=f"CUSTOM_V{r.version}",
                                action=r.action,
                                severity="ERROR" if r.action == "DENY" else "WARNING",
                                explanation=(
                                    f"Custom rule {r.rule_id}: {ln.hcpcs_code} requires one of modifiers "
                                    f"{sorted(req)} (found {sorted(mod_set) or 'none'})."
                                ),
                                submitted_units=ln.units,
                            )
                        )

            if ln.hcpcs_code in excl_rules:
                for r in excl_rules[ln.hcpcs_code]:
                    if not _setting_matches(r.setting, ln.claim_setting):
                        continue
                    if not (r.effective_date <= ln.dos <= r.deletion_date):
                        continue
                    if r.col2_code and r.col2_code not in codes_in_enc:
                        continue
                    paired = r.col2_code
                    fired.append(
                        FiredEdit(
                            claim_id=ln.claim_id,
                            line_num=ln.line_num,
                            beneficiary_id=ln.beneficiary_id,
                            provider_id=ln.provider_id,
                            claim_setting=ln.claim_setting,
                            dos=ln.dos,
                            quarter=quarter,
                            hcpcs_code=ln.hcpcs_code,
                            edit_type="CUSTOM_CODE_EXCLUSION",
                            rule_id=r.rule_id,
                            cms_table_version=f"CUSTOM_V{r.version}",
                            action=r.action,
                            severity="ERROR" if r.action == "DENY" else "WARNING",
                            explanation=(
                                f"Custom exclusion rule {r.rule_id}: {ln.hcpcs_code} excluded"
                                + (f" when billed with {paired}" if paired else "")
                                + f" (DOS={ln.dos})."
                            ),
                            paired_code=paired,
                            submitted_units=ln.units,
                        )
                    )

    return fired


def _edit_key(e: FiredEdit) -> tuple[str, int, str, str, str]:
    return (e.claim_id, e.line_num, e.hcpcs_code, e.rule_id, e.edit_type)


def simulate_rule_impact(
    candidate: CustomRuleSpec | RuleDSL,
    *,
    claim_lines: Sequence[ClaimLine] | None = None,
    parquet_path: str | Path | None = None,
    max_lines: int = 50_000,
    active_rules: Iterable[CustomRuleSpec] = (),
    baseline_edits: Sequence[FiredEdit] | None = None,
    sample_limit: int = 10,
) -> SimulationReport:
    t0 = time.perf_counter()
    spec = candidate.to_spec() if isinstance(candidate, RuleDSL) else RuleDSL.from_spec(candidate).to_spec()
    if claim_lines is not None:
        lines = list(claim_lines[:max_lines]) if max_lines > 0 else list(claim_lines)
    elif parquet_path is not None:
        lines = _load_claim_lines_from_parquet(parquet_path, max_lines=max_lines)
    else:
        lines = []

    active_list = [r for r in active_rules if r.status == "ACTIVE"]
    shadow_rules = [r for r in active_list if r.rule_id != spec.rule_id]
    if spec.status != "RETIRED":
        shadow_rules.append(spec)

    if baseline_edits is not None:
        before_edits = list(baseline_edits)
        cms_base = [e for e in baseline_edits if not e.edit_type.startswith("CUSTOM_")]
        after_edits = cms_base + _evaluate_custom_rules_on_lines(lines, shadow_rules)
    else:
        before_edits = _evaluate_custom_rules_on_lines(lines, active_list)
        after_edits = _evaluate_custom_rules_on_lines(lines, shadow_rules)

    before_map = {_edit_key(e): e for e in before_edits}
    after_map = {_edit_key(e): e for e in after_edits}

    newly_fired = [e for k, e in after_map.items() if k not in before_map]
    suppressed = [e for k, e in before_map.items() if k not in after_map]

    code_counter: Counter[str] = Counter()
    for e in newly_fired:
        code_counter[e.hcpcs_code] += 1
        if e.paired_code:
            code_counter[e.paired_code] += 1
    for e in suppressed:
        code_counter[e.hcpcs_code] += 1
        if e.paired_code:
            code_counter[e.paired_code] += 1

    before_count = len(before_edits)
    after_count = len(after_edits)
    delta_count = after_count - before_count
    delta_pct = round((delta_count / before_count) * 100.0, 2) if before_count > 0 else (100.0 if after_count > 0 else 0.0)

    def _to_sample(e: FiredEdit, change_type: str) -> SimulationSample:
        return SimulationSample(
            claim_id=e.claim_id,
            line_num=e.line_num,
            dos=e.dos,
            claim_setting=e.claim_setting,
            hcpcs_code=e.hcpcs_code,
            paired_code=e.paired_code,
            rule_id=e.rule_id,
            edit_type=e.edit_type,
            change_type=change_type,
            explanation=e.explanation,
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return SimulationReport(
        rule_id=spec.rule_id,
        lines_evaluated=len(lines),
        before_edit_count=before_count,
        after_edit_count=after_count,
        delta_count=delta_count,
        delta_pct=delta_pct,
        newly_fired_count=len(newly_fired),
        suppressed_count=len(suppressed),
        top_affected_codes=tuple(code_counter.most_common(10)),
        samples_newly_fired=tuple(_to_sample(e, "NEWLY_FIRED") for e in newly_fired[:sample_limit]),
        samples_suppressed=tuple(_to_sample(e, "SUPPRESSED") for e in suppressed[:sample_limit]),
        elapsed_ms=elapsed_ms,
    )
