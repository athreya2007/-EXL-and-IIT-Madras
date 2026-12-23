"""Edit accuracy verification against tests/golden_dataset.py.

Builds an in-memory CatalogSnapshot via HotReloadManager.register_quarter_tables()
and evaluates every GoldenCase with StreamEvaluator.evaluate_batch().
Asserts Precision == 1.0, Recall == 1.0, and F1 == 1.0 across all golden cases.
"""

from __future__ import annotations

from collections import defaultdict

import pytest

from contracts.schemas import ClaimLine, CustomRuleSpec, FiredEdit, QUARTER_TO_VERSION
from engine.catalog import HotReloadManager, QuarterTables
from engine.models import MUEEntry, PTPEntry
from engine.stream_runner import StreamEvaluator
from tests.golden_dataset import (
    GOLDEN_CASES,
    GOLDEN_CUSTOM_RULES,
    GOLDEN_MUE_RULES,
    GOLDEN_PTP_RULES,
    GoldenCase,
)


def _build_golden_manager(*, include_custom: bool = False) -> HotReloadManager:
    ptp_by_q: dict[str, dict[str, dict[tuple[str, str], list[PTPEntry]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    mue_by_q: dict[str, dict[str, dict[str, MUEEntry]]] = defaultdict(
        lambda: defaultdict(dict)
    )

    for rule in GOLDEN_PTP_RULES:
        ptp_by_q[rule.quarter][rule.claim_setting][(rule.col1, rule.col2)].append(
            (rule.effective_date, rule.deletion_date, int(rule.modifier_indicator))
        )

    for rule in GOLDEN_MUE_RULES:
        mue_by_q[rule.quarter][rule.claim_setting][rule.hcpcs_code] = (
            rule.mue_value,
            rule.mai,
        )

    manager = HotReloadManager(auto_load=False)
    for quarter in sorted(set(ptp_by_q) | set(mue_by_q)):
        ptp_frozen = {
            setting: {pair: tuple(entries) for pair, entries in pairs.items()}
            for setting, pairs in ptp_by_q[quarter].items()
        }
        mue_frozen = {
            setting: dict(codes) for setting, codes in mue_by_q[quarter].items()
        }
        qt = QuarterTables(
            quarter=quarter,
            version=QUARTER_TO_VERSION.get(quarter, quarter),
            ptp=ptp_frozen,
            mue=mue_frozen,
            ptp_row_count=sum(len(v) for s in ptp_frozen.values() for v in s.values()),
            mue_row_count=sum(len(v) for v in mue_frozen.values()),
        )
        manager.register_quarter_tables(qt)

    if include_custom:
        custom_specs = [
            CustomRuleSpec(
                rule_id=r.rule_id,
                version=1,
                name=r.rule_id,
                rule_type=r.rule_type,
                status="ACTIVE",
                setting=r.claim_setting,
                effective_date=r.effective_date,
                deletion_date=r.deletion_date,
                col1_code=r.primary_code,
                col2_code=r.secondary_code,
                modifier_indicator=int(r.modifier_indicator),
                mue_value=r.mue_value or 0,
                mai=r.mai or 1,
                required_modifiers=r.required_modifiers,
                description=r.description,
            )
            for r in GOLDEN_CUSTOM_RULES
        ]
        manager.swap_custom_rules(custom_specs)

    return manager


def _normalize_edit_type(edit_type: str) -> str:
    upper = edit_type.upper()
    if upper.startswith("CUSTOM"):
        return "CUSTOM"
    if upper.startswith("PTP"):
        return "PTP"
    if upper.startswith("MUE"):
        return "MUE"
    return upper


def _evaluate_case(case: GoldenCase, evaluator_std: StreamEvaluator, evaluator_custom: StreamEvaluator) -> list[FiredEdit]:
    lines = [
        ClaimLine(
            claim_id=ln.claim_id,
            line_num=ln.line_num,
            beneficiary_id=ln.beneficiary_id,
            provider_id=ln.provider_id,
            claim_setting=ln.claim_setting,
            dos=ln.dos,
            hcpcs_code=ln.hcpcs_code,
            modifiers=ln.modifiers,
            units=ln.units,
        )
        for ln in case.lines
    ]
    evaluator = evaluator_custom if case.include_custom_rules else evaluator_std
    return evaluator.evaluate_batch(lines)


def _match_key_actual(edit: FiredEdit) -> tuple[str, str, int, str]:
    return (_normalize_edit_type(edit.edit_type), edit.claim_id, edit.line_num, edit.hcpcs_code)


def _match_key_expected(edit_type: str, claim_id: str, line_num: int, hcpcs_code: str) -> tuple[str, str, int, str]:
    return (edit_type.upper(), claim_id, line_num, hcpcs_code)


def test_golden_dataset_size_and_categories() -> None:
    assert len(GOLDEN_CASES) >= 30
    categories = {c.category for c in GOLDEN_CASES}
    required = {
        "ptp_ccmi_0",
        "ptp_ccmi_1_no_mod",
        "ptp_ccmi_1_bypass",
        "ptp_ccmi_1_non_bypass",
        "ptp_ccmi_9",
        "date_boundary",
        "leading_zero",
        "mue_mai_1",
        "mue_mai_2",
        "mue_mai_3",
        "setting_isolation",
        "temporal_routing",
        "custom_rules",
    }
    assert required.issubset(categories), f"Missing categories: {required - categories}"


def test_golden_accuracy_precision_recall_f1_perfect() -> None:
    eval_std = StreamEvaluator(_build_golden_manager(include_custom=False))
    eval_custom = StreamEvaluator(_build_golden_manager(include_custom=True))

    tp = fp = fn = 0
    mismatches: list[str] = []

    for case in GOLDEN_CASES:
        actual_edits = _evaluate_case(case, eval_std, eval_custom)
        exp_remaining = [
            _match_key_expected(e.edit_type, e.claim_id, e.line_num, e.hcpcs_code)
            for e in case.expected_edits
        ]
        act_remaining = [_match_key_actual(a) for a in actual_edits]

        for ak in list(act_remaining):
            if ak in exp_remaining:
                tp += 1
                exp_remaining.remove(ak)
                act_remaining.remove(ak)

        fp += len(act_remaining)
        fn += len(exp_remaining)

        if act_remaining or exp_remaining:
            mismatches.append(
                f"{case.case_id}: unexpected={act_remaining}, missing={exp_remaining}"
            )

        for exp in case.expected_edits:
            if not exp.rule_substring:
                continue
            target_key = _match_key_expected(exp.edit_type, exp.claim_id, exp.line_num, exp.hcpcs_code)
            matching_actuals = [a for a in actual_edits if _match_key_actual(a) == target_key]
            if matching_actuals and not any(
                exp.rule_substring in a.rule_id or exp.rule_substring in a.explanation
                for a in matching_actuals
            ):
                mismatches.append(
                    f"{case.case_id}: rule_substring={exp.rule_substring!r} missing"
                )

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 1.0

    print(
        f"\n[GOLDEN ACCURACY] cases={len(GOLDEN_CASES)} TP={tp} FP={fp} FN={fn} "
        f"Precision={precision:.4f} Recall={recall:.4f} F1={f1:.4f}"
    )
    assert not mismatches, "Accuracy mismatches:\n" + "\n".join(mismatches)
    assert precision == 1.0
    assert recall == 1.0
    assert f1 == 1.0


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=[c.case_id for c in GOLDEN_CASES])
def test_individual_golden_case(case: GoldenCase) -> None:
    eval_std = StreamEvaluator(_build_golden_manager(include_custom=False))
    eval_custom = StreamEvaluator(_build_golden_manager(include_custom=True))
    actual_edits = _evaluate_case(case, eval_std, eval_custom)
    expected_keys = sorted(
        _match_key_expected(e.edit_type, e.claim_id, e.line_num, e.hcpcs_code)
        for e in case.expected_edits
    )
    actual_keys = sorted(_match_key_actual(a) for a in actual_edits)
    assert actual_keys == expected_keys
