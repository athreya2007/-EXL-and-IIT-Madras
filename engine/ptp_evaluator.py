"""O(1) deterministic CMS NCCI Procedure-to-Procedure (PTP) evaluator.

Indexed as: setting -> {(col1_code, col2_code): tuple[(eff_date, del_date, modifier_indicator), ...]}.
All checks are pure Python with zero locks, zero database calls, and zero
explanation string allocations for clean lines.
"""

from __future__ import annotations

from collections.abc import Sequence

from contracts.schemas import ClaimLine, FiredEdit
from engine.explainer import build_ptp_edit
from engine.models import PTPEntry, has_bypass_modifier

PTPTable = dict[tuple[str, str], tuple[PTPEntry, ...]]


def evaluate_ptp_encounter(
    lines: Sequence[ClaimLine],
    ptp_by_setting: dict[str, PTPTable],
    quarter: str,
    cms_table_version: str,
    out: list[FiredEdit],
) -> int:
    """Evaluate all PTP pairs within a single (beneficiary_id, dos) encounter.

    Appends FiredEdit records directly to ``out`` and returns count of fired edits.
    """
    n = len(lines)
    if n < 2 or not ptp_by_setting:
        return 0

    fired = 0
    first_setting = lines[0].claim_setting
    single_setting = True
    for idx in range(1, n):
        if lines[idx].claim_setting != first_setting:
            single_setting = False
            break

    if single_setting:
        table = ptp_by_setting.get(first_setting)
        if not table:
            return 0
        fired += _eval_same_setting(lines, table, quarter, cms_table_version, out)
        return fired

    by_setting: dict[str, list[ClaimLine]] = {}
    for line in lines:
        bucket = by_setting.get(line.claim_setting)
        if bucket is None:
            by_setting[line.claim_setting] = [line]
        else:
            bucket.append(line)

    for setting, setting_lines in by_setting.items():
        if len(setting_lines) < 2:
            continue
        table = ptp_by_setting.get(setting)
        if not table:
            continue
        fired += _eval_same_setting(setting_lines, table, quarter, cms_table_version, out)

    return fired


def _eval_same_setting(
    lines: Sequence[ClaimLine],
    table: PTPTable,
    quarter: str,
    cms_table_version: str,
    out: list[FiredEdit],
) -> int:
    """Evaluate ordered pairs among lines sharing one claim_setting."""
    fired = 0
    n = len(lines)
    table_get = table.get
    append = out.append

    seen_col1: dict[str, ClaimLine] = {}
    for line in lines:
        code = line.hcpcs_code
        if code not in seen_col1:
            seen_col1[code] = line

    if len(seen_col1) == 1 and n > 1:
        col1_code, col1_line = next(iter(seen_col1.items()))
        entries = table_get((col1_code, col1_code))
        if not entries:
            return 0
        for j in range(1, n):
            col2_line = lines[j]
            dos = col2_line.dos
            for eff, dele, mi in entries:
                if eff <= dos <= dele:
                    if mi == 9:
                        break
                    if mi == 0 or (
                        mi == 1
                        and not (
                            has_bypass_modifier(col2_line.modifiers)
                            or has_bypass_modifier(col1_line.modifiers)
                        )
                    ):
                        append(
                            build_ptp_edit(
                                col1_line, col2_line, quarter, cms_table_version, eff, dele, mi
                            )
                        )
                        fired += 1
                    break
        return fired

    for col1_code, col1_line in seen_col1.items():
        col1_has_bypass = has_bypass_modifier(col1_line.modifiers)
        for j in range(n):
            col2_line = lines[j]
            col2_code = col2_line.hcpcs_code
            if col2_code == col1_code and col2_line is col1_line:
                continue
            entries = table_get((col1_code, col2_code))
            if entries is None:
                continue
            dos = col2_line.dos
            for eff, dele, mi in entries:
                if eff <= dos <= dele:
                    if mi == 9:
                        break
                    if mi == 0:
                        append(
                            build_ptp_edit(
                                col1_line, col2_line, quarter, cms_table_version, eff, dele, 0
                            )
                        )
                        fired += 1
                        break
                    if mi == 1:
                        if not (col1_has_bypass or has_bypass_modifier(col2_line.modifiers)):
                            append(
                                build_ptp_edit(
                                    col1_line, col2_line, quarter, cms_table_version, eff, dele, 1
                                )
                            )
                            fired += 1
                        break
    return fired
