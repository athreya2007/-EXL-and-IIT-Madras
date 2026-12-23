"""Lazy deterministic explanation formatter for fired NCCI and custom edits.

IMPORTANT: Functions in this module are ONLY called after an edit has already
fired. Clean lines never allocate explanation strings.
"""

from __future__ import annotations

from contracts.schemas import DELETION_SENTINEL, ClaimLine, CustomRuleSpec, FiredEdit


def _fmt_date(yyyymmdd: int) -> str:
    """Format an integer YYYYMMDD date as YYYY-MM-DD (or 'open/active' for sentinel)."""
    if yyyymmdd >= DELETION_SENTINEL:
        return "open/active"
    s = str(yyyymmdd)
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def _fmt_mods(mods: tuple[str, ...]) -> str:
    return ", ".join(mods) if mods else "none"


def build_ptp_edit(
    col1_line: ClaimLine,
    col2_line: ClaimLine,
    quarter: str,
    cms_table_version: str,
    effective_date: int,
    deletion_date: int,
    modifier_indicator: int,
) -> FiredEdit:
    """Build a FiredEdit for a CMS NCCI PTP violation on col2_line."""
    col1 = col1_line.hcpcs_code
    col2 = col2_line.hcpcs_code
    rule_id = f"CMS-PTP-{quarter}-{col2_line.claim_setting.upper()}-{col1}-{col2}"
    eff_s = _fmt_date(effective_date)
    del_s = _fmt_date(deletion_date)
    dos_s = _fmt_date(col2_line.dos)
    mods_s = _fmt_mods(col2_line.modifiers)

    if modifier_indicator == 0:
        reason = (
            f"Modifier indicator (CCMI) is 0 (never allowed to bypass); "
            f"modifiers on {col2} ({mods_s}) cannot override this edit."
        )
    else:
        reason = (
            f"Modifier indicator (CCMI) is 1 (bypass allowed with an official NCCI modifier), "
            f"but modifiers on {col2} ({mods_s}) do not include an eligible bypass modifier."
        )

    explanation = (
        f"PTP conflict in {cms_table_version} ({quarter}, {col2_line.claim_setting}): "
        f"Column 2 code {col2} is bundled into Column 1 code {col1} for DOS {dos_s} "
        f"(effective {eff_s} to {del_s}). {reason}"
    )

    return FiredEdit(
        claim_id=col2_line.claim_id,
        line_num=col2_line.line_num,
        beneficiary_id=col2_line.beneficiary_id,
        provider_id=col2_line.provider_id,
        claim_setting=col2_line.claim_setting,
        dos=col2_line.dos,
        quarter=quarter,
        hcpcs_code=col2,
        edit_type="PTP",
        rule_id=rule_id,
        cms_table_version=cms_table_version,
        action="DENY",
        severity="ERROR",
        explanation=explanation,
        paired_code=col1,
        modifier_indicator=modifier_indicator,
        submitted_units=col2_line.units,
    )


def build_mue_edit(
    line: ClaimLine,
    quarter: str,
    cms_table_version: str,
    mue_limit: int,
    mai: int,
    submitted_units: int,
    claim_count: int = 1,
) -> FiredEdit:
    """Build a FiredEdit for a CMS NCCI MUE violation."""
    code = line.hcpcs_code
    rule_id = f"CMS-MUE-{quarter}-{line.claim_setting.upper()}-{code}"
    dos_s = _fmt_date(line.dos)

    if mai == 1:
        scope = "per claim line (MAI 1)"
    else:
        claim_note = f" across {claim_count} claims" if claim_count > 1 else " across lines on this DOS"
        scope = f"per beneficiary/provider/DOS{claim_note} (MAI {mai})"

    explanation = (
        f"MUE limit exceeded in {cms_table_version} ({quarter}, {line.claim_setting}): "
        f"code {code} submitted {submitted_units} units on DOS {dos_s}, exceeding the "
        f"MUE cap of {mue_limit} units evaluated {scope}."
    )

    return FiredEdit(
        claim_id=line.claim_id,
        line_num=line.line_num,
        beneficiary_id=line.beneficiary_id,
        provider_id=line.provider_id,
        claim_setting=line.claim_setting,
        dos=line.dos,
        quarter=quarter,
        hcpcs_code=code,
        edit_type="MUE",
        rule_id=rule_id,
        cms_table_version=cms_table_version,
        action="DENY",
        severity="ERROR",
        explanation=explanation,
        mue_limit=mue_limit,
        mai=mai,
        submitted_units=submitted_units,
    )


def build_custom_ptp_edit(
    rule: CustomRuleSpec,
    col1_line: ClaimLine,
    col2_line: ClaimLine,
    quarter: str,
) -> FiredEdit:
    """Build a FiredEdit for a custom PTP_PAIR rule."""
    eff_s = _fmt_date(rule.effective_date)
    del_s = _fmt_date(rule.deletion_date)
    dos_s = _fmt_date(col2_line.dos)
    mods_s = _fmt_mods(col2_line.modifiers)
    mi = rule.modifier_indicator

    if mi == 0:
        mi_note = f"CCMI 0 (bypass disallowed; modifiers on {col2_line.hcpcs_code}: {mods_s})"
    else:
        mi_note = (
            f"CCMI 1 (bypass modifier required; modifiers on {col2_line.hcpcs_code}: {mods_s} "
            f"do not include an official NCCI bypass modifier)"
        )

    explanation = (
        f"Custom PTP rule {rule.rule_id} v{rule.version} ({rule.name}): "
        f"{col2_line.hcpcs_code} bundled into {col1_line.hcpcs_code} on DOS {dos_s} "
        f"({col2_line.claim_setting}, effective {eff_s} to {del_s}). {mi_note}."
    )

    severity = "ERROR" if rule.action == "DENY" else "WARNING"
    return FiredEdit(
        claim_id=col2_line.claim_id,
        line_num=col2_line.line_num,
        beneficiary_id=col2_line.beneficiary_id,
        provider_id=col2_line.provider_id,
        claim_setting=col2_line.claim_setting,
        dos=col2_line.dos,
        quarter=quarter,
        hcpcs_code=col2_line.hcpcs_code,
        edit_type="CUSTOM_PTP_PAIR",
        rule_id=rule.rule_id,
        cms_table_version=f"custom-v{rule.version}",
        action=rule.action,
        severity=severity,
        explanation=explanation,
        paired_code=col1_line.hcpcs_code,
        modifier_indicator=mi,
        submitted_units=col2_line.units,
    )


def build_custom_mue_edit(
    rule: CustomRuleSpec,
    line: ClaimLine,
    quarter: str,
    submitted_units: int,
    claim_count: int = 1,
) -> FiredEdit:
    """Build a FiredEdit for a custom MUE_LIMIT rule."""
    dos_s = _fmt_date(line.dos)
    if rule.mai == 1:
        scope = "per claim line (MAI 1)"
    else:
        claim_note = f" across {claim_count} claims" if claim_count > 1 else " on this DOS"
        scope = f"aggregated per beneficiary/provider/DOS{claim_note} (MAI {rule.mai})"

    explanation = (
        f"Custom MUE rule {rule.rule_id} v{rule.version} ({rule.name}): "
        f"code {line.hcpcs_code} submitted {submitted_units} units on DOS {dos_s} "
        f"({line.claim_setting}), exceeding limit of {rule.mue_value} {scope}."
    )

    severity = "ERROR" if rule.action == "DENY" else "WARNING"
    return FiredEdit(
        claim_id=line.claim_id,
        line_num=line.line_num,
        beneficiary_id=line.beneficiary_id,
        provider_id=line.provider_id,
        claim_setting=line.claim_setting,
        dos=line.dos,
        quarter=quarter,
        hcpcs_code=line.hcpcs_code,
        edit_type="CUSTOM_MUE_LIMIT",
        rule_id=rule.rule_id,
        cms_table_version=f"custom-v{rule.version}",
        action=rule.action,
        severity=severity,
        explanation=explanation,
        mue_limit=rule.mue_value,
        mai=rule.mai,
        submitted_units=submitted_units,
    )


def build_custom_modifier_edit(
    rule: CustomRuleSpec,
    line: ClaimLine,
    quarter: str,
) -> FiredEdit:
    """Build a FiredEdit for a custom MODIFIER_REQUIRED rule."""
    dos_s = _fmt_date(line.dos)
    req_s = ", ".join(rule.required_modifiers) if rule.required_modifiers else "unspecified"
    mods_s = _fmt_mods(line.modifiers)
    explanation = (
        f"Custom modifier rule {rule.rule_id} v{rule.version} ({rule.name}): "
        f"code {line.hcpcs_code} on DOS {dos_s} ({line.claim_setting}) requires one of "
        f"modifier(s) [{req_s}], but submitted modifiers were [{mods_s}]."
    )

    severity = "ERROR" if rule.action == "DENY" else "WARNING"
    return FiredEdit(
        claim_id=line.claim_id,
        line_num=line.line_num,
        beneficiary_id=line.beneficiary_id,
        provider_id=line.provider_id,
        claim_setting=line.claim_setting,
        dos=line.dos,
        quarter=quarter,
        hcpcs_code=line.hcpcs_code,
        edit_type="CUSTOM_MODIFIER_REQUIRED",
        rule_id=rule.rule_id,
        cms_table_version=f"custom-v{rule.version}",
        action=rule.action,
        severity=severity,
        explanation=explanation,
        submitted_units=line.units,
    )


def build_custom_exclusion_edit(
    rule: CustomRuleSpec,
    line: ClaimLine,
    quarter: str,
) -> FiredEdit:
    """Build a FiredEdit for a custom CODE_EXCLUSION rule."""
    dos_s = _fmt_date(line.dos)
    eff_s = _fmt_date(rule.effective_date)
    del_s = _fmt_date(rule.deletion_date)
    explanation = (
        f"Custom code exclusion rule {rule.rule_id} v{rule.version} ({rule.name}): "
        f"code {line.hcpcs_code} is excluded for {line.claim_setting} on DOS {dos_s} "
        f"(effective {eff_s} to {del_s})."
    )

    severity = "ERROR" if rule.action == "DENY" else "WARNING"
    return FiredEdit(
        claim_id=line.claim_id,
        line_num=line.line_num,
        beneficiary_id=line.beneficiary_id,
        provider_id=line.provider_id,
        claim_setting=line.claim_setting,
        dos=line.dos,
        quarter=quarter,
        hcpcs_code=line.hcpcs_code,
        edit_type="CUSTOM_CODE_EXCLUSION",
        rule_id=rule.rule_id,
        cms_table_version=f"custom-v{rule.version}",
        action=rule.action,
        severity=severity,
        explanation=explanation,
        submitted_units=line.units,
    )
