"""Static deterministic duplicate and conflict checker.

Checks a candidate ``CustomRuleSpec`` against:
1. Self-referential / malformed definitions
2. Active custom rules (exact duplicates, overlapping date ranges, contradictory
   modifier indicators / MUE thresholds / required modifiers)
3. Loaded CMS NCCI snapshots (PTP pairs + MUE caps), supporting Duck-typed
   ``CatalogSnapshot`` / ``QuarterTables`` objects from ``engine.catalog`` as well
   as plain dict structures for unit tests.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from contracts.schemas import ConflictItem, ConflictReport, CustomRuleSpec
from rules.dsl import RuleDSL


def _dates_overlap(eff1: int, del1: int, eff2: int, del2: int) -> bool:
    return eff1 <= del2 and eff2 <= del1


def _settings_overlap(s1: str, s2: str) -> bool:
    a = (s1 or "all").lower()
    b = (s2 or "all").lower()
    return a == "all" or b == "all" or a == b


def _extract_ptp_entries(catalog_snapshot: Any, col1: str, col2: str, setting: str) -> list[tuple[str, str, int, int, int]]:
    results: list[tuple[str, str, int, int, int]] = []
    if catalog_snapshot is None:
        return results

    quarters = getattr(catalog_snapshot, "quarters", None)
    if quarters is None and isinstance(catalog_snapshot, dict):
        quarters = catalog_snapshot.get("quarters")
    if not isinstance(quarters, dict):
        return results

    key = (col1, col2)
    for quarter_name, qtables in quarters.items():
        ptp_map = (
            getattr(qtables, "ptp_tables", None)
            or getattr(qtables, "ptp_by_setting", None)
            or getattr(qtables, "ptp", None)
        )
        if ptp_map is None and isinstance(qtables, dict):
            ptp_map = qtables.get("ptp_tables") or qtables.get("ptp")
        if not isinstance(ptp_map, dict):
            continue

        for tbl_setting, index in ptp_map.items():
            if not _settings_overlap(setting, str(tbl_setting)):
                continue
            if not isinstance(index, dict):
                continue
            rows = index.get(key)
            if not rows:
                continue
            for row in rows:
                if len(row) >= 3:
                    eff, dele, ccmi = int(row[0]), int(row[1]), int(row[2])
                    results.append((str(quarter_name), str(tbl_setting), eff, dele, ccmi))
    return results


def _extract_mue_entries(catalog_snapshot: Any, code: str, setting: str) -> list[tuple[str, str, int, int]]:
    results: list[tuple[str, str, int, int]] = []
    if catalog_snapshot is None:
        return results

    quarters = getattr(catalog_snapshot, "quarters", None)
    if quarters is None and isinstance(catalog_snapshot, dict):
        quarters = catalog_snapshot.get("quarters")
    if not isinstance(quarters, dict):
        return results

    for quarter_name, qtables in quarters.items():
        mue_map = (
            getattr(qtables, "mue_tables", None)
            or getattr(qtables, "mue_by_setting", None)
            or getattr(qtables, "mue", None)
        )
        if mue_map is None and isinstance(qtables, dict):
            mue_map = qtables.get("mue_tables") or qtables.get("mue")
        if not isinstance(mue_map, dict):
            continue

        for tbl_setting, index in mue_map.items():
            if not _settings_overlap(setting, str(tbl_setting)):
                continue
            if not isinstance(index, dict):
                continue
            val = index.get(code)
            if val is None:
                continue
            if isinstance(val, (tuple, list)) and len(val) >= 2:
                mue_val, mai = int(val[0]), int(val[1])
            else:
                mue_val = int(getattr(val, "mue_value", getattr(val, "limit", 0)))
                mai = int(getattr(val, "mai", 1))
            results.append((str(quarter_name), str(tbl_setting), mue_val, mai))
    return results


def check_conflicts(
    candidate: CustomRuleSpec | RuleDSL,
    active_rules: Iterable[CustomRuleSpec] = (),
    catalog_snapshot: Any = None,
) -> ConflictReport:
    """Run deterministic duplicate & conflict checks for a candidate rule."""
    spec = candidate.to_spec() if isinstance(candidate, RuleDSL) else RuleDSL.from_spec(candidate).to_spec()
    conflicts: list[ConflictItem] = []

    if spec.rule_type in {"PTP_PAIR", "CODE_EXCLUSION"} and spec.col1_code and spec.col1_code == spec.col2_code:
        conflicts.append(
            ConflictItem(
                conflict_type="SELF_REFERENCE",
                severity="ERROR",
                source="CUSTOM_RULE",
                existing_rule_id=spec.rule_id,
                message=f"Rule references the same code ({spec.col1_code}) for both col1 and col2.",
                details={"col1_code": spec.col1_code, "col2_code": spec.col2_code},
            )
        )

    for existing in active_rules:
        if existing.status != "ACTIVE" or existing.rule_id == spec.rule_id:
            continue
        if not _settings_overlap(spec.setting, existing.setting):
            continue
        if not _dates_overlap(spec.effective_date, spec.deletion_date, existing.effective_date, existing.deletion_date):
            continue

        if spec.rule_type == "PTP_PAIR" and existing.rule_type == "PTP_PAIR":
            same_pair = spec.col1_code == existing.col1_code and spec.col2_code == existing.col2_code
            rev_pair = spec.col1_code == existing.col2_code and spec.col2_code == existing.col1_code
            if same_pair:
                exact_dates = (
                    spec.effective_date == existing.effective_date
                    and spec.deletion_date == existing.deletion_date
                )
                if spec.modifier_indicator == existing.modifier_indicator and exact_dates:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="DUPLICATE",
                            severity="ERROR",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Exact duplicate of active rule {existing.rule_id} "
                                f"for PTP pair ({spec.col1_code}, {spec.col2_code})."
                            ),
                            details={
                                "col1_code": spec.col1_code,
                                "col2_code": spec.col2_code,
                                "modifier_indicator": spec.modifier_indicator,
                            },
                        )
                    )
                elif spec.modifier_indicator != existing.modifier_indicator:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="CONTRADICTION",
                            severity="ERROR",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Contradictory modifier indicator for ({spec.col1_code}, {spec.col2_code}): "
                                f"candidate CCMI={spec.modifier_indicator} vs active {existing.rule_id} "
                                f"CCMI={existing.modifier_indicator}."
                            ),
                            details={
                                "candidate_ccmi": spec.modifier_indicator,
                                "existing_ccmi": existing.modifier_indicator,
                            },
                        )
                    )
                else:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="OVERLAP",
                            severity="WARNING",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Overlapping date range with active rule {existing.rule_id} "
                                f"for PTP pair ({spec.col1_code}, {spec.col2_code})."
                            ),
                            details={
                                "candidate_dates": [spec.effective_date, spec.deletion_date],
                                "existing_dates": [existing.effective_date, existing.deletion_date],
                            },
                        )
                    )
            elif rev_pair:
                conflicts.append(
                    ConflictItem(
                        conflict_type="OVERLAP",
                        severity="WARNING",
                        source="CUSTOM_RULE",
                        existing_rule_id=existing.rule_id,
                        message=(
                            f"Reverse PTP pair ({spec.col1_code}, {spec.col2_code}) conflicts with "
                            f"active rule {existing.rule_id} ({existing.col1_code}, {existing.col2_code})."
                        ),
                        details={"reversed_with": existing.rule_id},
                    )
                )

        elif spec.rule_type == "MUE_LIMIT" and existing.rule_type == "MUE_LIMIT":
            if spec.col1_code == existing.col1_code:
                if spec.mue_value == existing.mue_value and spec.mai == existing.mai:
                    ctype = (
                        "DUPLICATE"
                        if (
                            spec.effective_date == existing.effective_date
                            and spec.deletion_date == existing.deletion_date
                        )
                        else "OVERLAP"
                    )
                    sev = "ERROR" if ctype == "DUPLICATE" else "WARNING"
                    conflicts.append(
                        ConflictItem(
                            conflict_type=ctype,
                            severity=sev,
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"{ctype.title()} MUE limit for {spec.col1_code}: "
                                f"max {spec.mue_value} (MAI {spec.mai}) matches {existing.rule_id}."
                            ),
                            details={"hcpcs_code": spec.col1_code, "mue_value": spec.mue_value, "mai": spec.mai},
                        )
                    )
                elif spec.mue_value < existing.mue_value:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="STRICTER",
                            severity="WARNING",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Stricter MUE threshold for {spec.col1_code}: candidate max {spec.mue_value} "
                                f"< active {existing.rule_id} max {existing.mue_value}."
                            ),
                            details={"candidate_mue": spec.mue_value, "existing_mue": existing.mue_value},
                        )
                    )
                elif spec.mue_value > existing.mue_value:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="LOOSER",
                            severity="WARNING",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Looser MUE threshold for {spec.col1_code}: candidate max {spec.mue_value} "
                                f"> active {existing.rule_id} max {existing.mue_value} (will not override stricter rule)."
                            ),
                            details={"candidate_mue": spec.mue_value, "existing_mue": existing.mue_value},
                        )
                    )
                else:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="CONTRADICTION",
                            severity="WARNING",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Different MAI for {spec.col1_code}: candidate MAI {spec.mai} "
                                f"vs active {existing.rule_id} MAI {existing.mai}."
                            ),
                            details={"candidate_mai": spec.mai, "existing_mai": existing.mai},
                        )
                    )

        elif spec.rule_type == "MODIFIER_REQUIRED" and existing.rule_type == "MODIFIER_REQUIRED":
            if spec.col1_code == existing.col1_code:
                cand_mods = set(spec.required_modifiers)
                exist_mods = set(existing.required_modifiers)
                if cand_mods == exist_mods:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="DUPLICATE",
                            severity="ERROR",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Duplicate MODIFIER_REQUIRED rule for {spec.col1_code} "
                                f"requiring {sorted(cand_mods)} (matches {existing.rule_id})."
                            ),
                            details={"hcpcs_code": spec.col1_code, "modifiers": sorted(cand_mods)},
                        )
                    )
                else:
                    conflicts.append(
                        ConflictItem(
                            conflict_type="OVERLAP",
                            severity="WARNING",
                            source="CUSTOM_RULE",
                            existing_rule_id=existing.rule_id,
                            message=(
                                f"Overlapping MODIFIER_REQUIRED rule for {spec.col1_code}: "
                                f"{sorted(cand_mods)} vs {sorted(exist_mods)} ({existing.rule_id})."
                            ),
                            details={"candidate_mods": sorted(cand_mods), "existing_mods": sorted(exist_mods)},
                        )
                    )

        elif spec.rule_type == "CODE_EXCLUSION" and existing.rule_type == "CODE_EXCLUSION":
            if spec.col1_code == existing.col1_code and spec.col2_code == existing.col2_code:
                conflicts.append(
                    ConflictItem(
                        conflict_type="DUPLICATE",
                        severity="ERROR",
                        source="CUSTOM_RULE",
                        existing_rule_id=existing.rule_id,
                        message=(
                            f"Duplicate CODE_EXCLUSION rule for {spec.col1_code}"
                            + (f" / {spec.col2_code}" if spec.col2_code else "")
                            + f" (matches {existing.rule_id})."
                        ),
                        details={"col1_code": spec.col1_code, "col2_code": spec.col2_code},
                    )
                )

    # Check against loaded CMS NCCI snapshots
    if spec.rule_type == "PTP_PAIR" and catalog_snapshot is not None:
        for quarter, tbl_setting, eff, dele, ccmi in _extract_ptp_entries(
            catalog_snapshot, spec.col1_code, spec.col2_code, spec.setting
        ):
            if ccmi == 9 or not _dates_overlap(spec.effective_date, spec.deletion_date, eff, dele):
                continue
            cms_id = f"CMS_PTP:{quarter}:{tbl_setting}:{spec.col1_code}:{spec.col2_code}"
            if ccmi == spec.modifier_indicator:
                conflicts.append(
                    ConflictItem(
                        conflict_type="DUPLICATE",
                        severity="WARNING",
                        source="CMS_PTP",
                        existing_rule_id=cms_id,
                        message=(
                            f"Duplicates CMS NCCI PTP pair ({spec.col1_code}, {spec.col2_code}) in "
                            f"{quarter} ({tbl_setting}) with identical CCMI={ccmi}."
                        ),
                        details={
                            "quarter": quarter,
                            "setting": tbl_setting,
                            "cms_ccmi": ccmi,
                            "cms_effective_date": eff,
                            "cms_deletion_date": dele,
                        },
                    )
                )
            elif spec.modifier_indicator == 0 and ccmi == 1:
                conflicts.append(
                    ConflictItem(
                        conflict_type="STRICTER",
                        severity="WARNING",
                        source="CMS_PTP",
                        existing_rule_id=cms_id,
                        message=(
                            f"Stricter than CMS NCCI PTP ({quarter}/{tbl_setting}): "
                            f"custom CCMI=0 prohibits bypass modifiers allowed by CMS CCMI=1."
                        ),
                        details={"quarter": quarter, "setting": tbl_setting, "cms_ccmi": ccmi, "custom_ccmi": 0},
                    )
                )
            elif spec.modifier_indicator == 1 and ccmi == 0:
                conflicts.append(
                    ConflictItem(
                        conflict_type="CONTRADICTION",
                        severity="ERROR",
                        source="CMS_PTP",
                        existing_rule_id=cms_id,
                        message=(
                            f"Contradicts CMS NCCI PTP ({quarter}/{tbl_setting}): "
                            f"custom CCMI=1 allows bypass modifiers where CMS mandates CCMI=0 (never bypass)."
                        ),
                        details={"quarter": quarter, "setting": tbl_setting, "cms_ccmi": ccmi, "custom_ccmi": 1},
                    )
                )

    elif spec.rule_type == "MUE_LIMIT" and catalog_snapshot is not None:
        for quarter, tbl_setting, cms_val, cms_mai in _extract_mue_entries(
            catalog_snapshot, spec.col1_code, spec.setting
        ):
            cms_id = f"CMS_MUE:{quarter}:{tbl_setting}:{spec.col1_code}"
            if spec.mue_value == cms_val and spec.mai == cms_mai:
                conflicts.append(
                    ConflictItem(
                        conflict_type="DUPLICATE",
                        severity="WARNING",
                        source="CMS_MUE",
                        existing_rule_id=cms_id,
                        message=(
                            f"Duplicates CMS MUE cap for {spec.col1_code} in {quarter} ({tbl_setting}): "
                            f"max {cms_val} units (MAI {cms_mai})."
                        ),
                        details={"quarter": quarter, "setting": tbl_setting, "cms_mue": cms_val, "cms_mai": cms_mai},
                    )
                )
            elif spec.mue_value < cms_val:
                conflicts.append(
                    ConflictItem(
                        conflict_type="STRICTER",
                        severity="WARNING",
                        source="CMS_MUE",
                        existing_rule_id=cms_id,
                        message=(
                            f"Stricter than CMS MUE ({quarter}/{tbl_setting}) for {spec.col1_code}: "
                            f"custom max {spec.mue_value} < CMS max {cms_val} (MAI {cms_mai})."
                        ),
                        details={
                            "quarter": quarter,
                            "setting": tbl_setting,
                            "cms_mue": cms_val,
                            "custom_mue": spec.mue_value,
                            "cms_mai": cms_mai,
                        },
                    )
                )
            elif spec.mue_value > cms_val:
                conflicts.append(
                    ConflictItem(
                        conflict_type="LOOSER",
                        severity="WARNING",
                        source="CMS_MUE",
                        existing_rule_id=cms_id,
                        message=(
                            f"Looser than CMS MUE ({quarter}/{tbl_setting}) for {spec.col1_code}: "
                            f"custom max {spec.mue_value} > CMS max {cms_val}. CMS cap will still fire first."
                        ),
                        details={
                            "quarter": quarter,
                            "setting": tbl_setting,
                            "cms_mue": cms_val,
                            "custom_mue": spec.mue_value,
                            "cms_mai": cms_mai,
                        },
                    )
                )

    has_conflicts = len(conflicts) > 0
    has_blocking = any(c.severity == "ERROR" for c in conflicts)

    if not conflicts:
        summary = "No duplicates or conflicts detected against active custom rules or loaded CMS NCCI tables."
    else:
        blocking_n = sum(1 for c in conflicts if c.severity == "ERROR")
        warn_n = sum(1 for c in conflicts if c.severity == "WARNING")
        summary = f"Found {len(conflicts)} finding(s): {blocking_n} blocking error(s), {warn_n} warning(s)."

    return ConflictReport(
        rule_id=spec.rule_id,
        has_conflicts=has_conflicts,
        has_blocking_conflicts=has_blocking,
        conflicts=tuple(conflicts),
        summary=summary,
    )
