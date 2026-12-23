"""O(1) deterministic CMS NCCI Medically Unlikely Edits (MUE) evaluator.

Partitioned by (quarter, claim_setting): setting -> {hcpcs_code: (mue_value, mai)}.
- MAI 1: line-level check (line.units > mue_value).
- MAI 2 / 3: aggregate units across ALL lines sharing
  (beneficiary_id, provider_id, hcpcs_code, dos), including across separate
  claims on the same DOS; fire once per group when total_units > mue_value.
"""

from __future__ import annotations

from collections.abc import Sequence

from contracts.schemas import ClaimLine, FiredEdit
from engine.explainer import build_mue_edit
from engine.models import MUEEntry, parse_mai

MUETable = dict[str, MUEEntry]

extract_mai = parse_mai


def evaluate_mue_encounter(
    lines: Sequence[ClaimLine],
    mue_by_setting: dict[str, MUETable],
    quarter: str,
    cms_table_version: str,
    out: list[FiredEdit],
) -> int:
    """Evaluate MUE edits for all lines in a single (beneficiary_id, dos) encounter.

    Appends FiredEdit records directly to ``out`` and returns count of fired edits.
    """
    if not lines or not mue_by_setting:
        return 0

    fired = 0
    append = out.append
    agg: dict[tuple[str, str, str, str, int], list[object]] | None = None

    for line in lines:
        table = mue_by_setting.get(line.claim_setting)
        if not table:
            continue
        entry = table.get(line.hcpcs_code)
        if entry is None:
            continue
        mue_value, mai = entry

        if mai == 1:
            if line.units > mue_value:
                append(
                    build_mue_edit(
                        line=line,
                        quarter=quarter,
                        cms_table_version=cms_table_version,
                        mue_limit=mue_value,
                        mai=1,
                        submitted_units=line.units,
                        claim_count=1,
                    )
                )
                fired += 1
        else:
            if agg is None:
                agg = {}
            key = (
                line.claim_setting,
                line.beneficiary_id,
                line.provider_id,
                line.hcpcs_code,
                line.dos,
            )
            bucket = agg.get(key)
            if bucket is None:
                agg[key] = [line.units, line, mue_value, mai, {line.claim_id}]
            else:
                bucket[0] = int(bucket[0]) + line.units  # type: ignore[arg-type]
                bucket[1] = line
                claims_seen = bucket[4]
                claims_seen.add(line.claim_id)  # type: ignore[union-attr]

    if agg is not None:
        for bucket in agg.values():
            total_units = int(bucket[0])  # type: ignore[arg-type]
            mue_value = int(bucket[2])  # type: ignore[arg-type]
            if total_units > mue_value:
                last_line = bucket[1]  # type: ignore[assignment]
                mai = int(bucket[3])  # type: ignore[arg-type]
                claims_seen = bucket[4]
                append(
                    build_mue_edit(
                        line=last_line,  # type: ignore[arg-type]
                        quarter=quarter,
                        cms_table_version=cms_table_version,
                        mue_limit=mue_value,
                        mai=mai,
                        submitted_units=total_units,
                        claim_count=len(claims_seen),  # type: ignore[arg-type]
                    )
                )
                fired += 1

    return fired
