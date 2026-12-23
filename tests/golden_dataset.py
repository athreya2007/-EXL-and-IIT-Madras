"""Hand-crafted golden accuracy dataset for NCCI PTP, MUE, temporal routing, and custom rules.

Contains 45 deterministic test cases designed to verify Precision == 1.0, Recall == 1.0,
and F1 == 1.0 across:
- PTP CCMI 0 (always fires on col2, even with bypass modifiers 59/XE)
- PTP CCMI 1 without modifier (fires on col2)
- PTP CCMI 1 with official bypass modifiers (59, XE, XS, XP, XU, 25, LT, RT -> suppressed)
- PTP CCMI 1 with non-bypass modifiers (22, 26, TC -> STILL fires)
- PTP CCMI 9 (not applicable -> never fires)
- Row-level effective_date / deletion_date boundaries (before, on eff, on del, after, 99991231)
- Leading-zero 5-char CPT/HCPCS codes (e.g., 00100, 00102, 00103)
- MUE MAI 1 (per-line check: 2 lines each at limit -> clean; 1 line over -> fires)
- MUE MAI 2 (DOS aggregation across same claim AND across separate claims)
- MUE MAI 3 (DOS aggregation across same claim AND across separate claims)
- Setting isolation (practitioner vs hospital vs dme)
- Temporal DOS quarter routing (2026Q4 vs 2027Q1)
- Custom rules (PTP_PAIR, MUE_LIMIT, MODIFIER_REQUIRED, CODE_EXCLUSION)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

SENTINEL_NO_END = 99991231


@dataclass(frozen=True)
class GoldenPTPRule:
    quarter: str
    claim_setting: str
    col1: str
    col2: str
    effective_date: int
    deletion_date: int
    modifier_indicator: str  # "0", "1", or "9"


@dataclass(frozen=True)
class GoldenMUERule:
    quarter: str
    claim_setting: str
    hcpcs_code: str
    mue_value: int
    mai: int  # 1, 2, or 3


@dataclass(frozen=True)
class GoldenCustomRule:
    rule_id: str
    rule_type: Literal["PTP_PAIR", "MUE_LIMIT", "MODIFIER_REQUIRED", "CODE_EXCLUSION"]
    claim_setting: str
    effective_date: int
    deletion_date: int
    primary_code: str = ""
    secondary_code: str = ""
    modifier_indicator: str = "0"
    mue_value: int | None = None
    mai: int | None = None
    required_modifiers: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class GoldenClaimLine:
    claim_id: str
    line_num: int
    beneficiary_id: str
    provider_id: str
    dos: int  # YYYYMMDD integer
    claim_setting: str
    hcpcs_code: str
    units: int = 1
    modifiers: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExpectedEdit:
    edit_type: Literal["PTP", "MUE", "CUSTOM"]
    claim_id: str
    line_num: int
    hcpcs_code: str
    rule_substring: str = ""


@dataclass(frozen=True)
class GoldenCase:
    case_id: str
    category: str
    description: str
    lines: tuple[GoldenClaimLine, ...]
    expected_edits: tuple[ExpectedEdit, ...] = field(default_factory=tuple)
    include_custom_rules: bool = False


GOLDEN_PTP_RULES: tuple[GoldenPTPRule, ...] = (
    # --- 2026Q4 practitioner ---
    GoldenPTPRule("2026Q4", "practitioner", "99213", "93000", 20200101, SENTINEL_NO_END, "0"),
    GoldenPTPRule("2026Q4", "practitioner", "29881", "29877", 20200101, SENTINEL_NO_END, "1"),
    GoldenPTPRule("2026Q4", "practitioner", "10060", "10061", 20200101, SENTINEL_NO_END, "9"),
    GoldenPTPRule("2026Q4", "practitioner", "00100", "00102", 20200101, SENTINEL_NO_END, "0"),
    GoldenPTPRule("2026Q4", "practitioner", "00100", "00103", 20200101, SENTINEL_NO_END, "1"),
    GoldenPTPRule("2026Q4", "practitioner", "45378", "45380", 20261015, 20261115, "0"),
    GoldenPTPRule("2026Q4", "practitioner", "36415", "36416", 20260101, SENTINEL_NO_END, "0"),
    GoldenPTPRule("2026Q4", "practitioner", "80053", "80048", 20200101, SENTINEL_NO_END, "0"),
    GoldenPTPRule("2026Q4", "practitioner", "20610", "20611", 20200101, SENTINEL_NO_END, "0"),
    # --- 2026Q4 hospital ---
    GoldenPTPRule("2026Q4", "hospital", "71045", "71046", 20200101, SENTINEL_NO_END, "0"),
    GoldenPTPRule("2026Q4", "hospital", "29881", "29877", 20200101, SENTINEL_NO_END, "1"),
    # --- 2026Q4 dme ---
    GoldenPTPRule("2026Q4", "dme", "E0100", "E0105", 20200101, SENTINEL_NO_END, "0"),
    # --- 2027Q1 practitioner ---
    GoldenPTPRule("2027Q1", "practitioner", "99213", "93000", 20200101, SENTINEL_NO_END, "0"),
    GoldenPTPRule("2027Q1", "practitioner", "99214", "96372", 20270101, SENTINEL_NO_END, "0"),
    GoldenPTPRule("2027Q1", "practitioner", "20610", "20611", 20270101, SENTINEL_NO_END, "9"),
)

GOLDEN_MUE_RULES: tuple[GoldenMUERule, ...] = (
    # --- 2026Q4 practitioner ---
    GoldenMUERule("2026Q4", "practitioner", "97110", 4, 1),
    GoldenMUERule("2026Q4", "practitioner", "97140", 2, 2),
    GoldenMUERule("2026Q4", "practitioner", "99213", 1, 2),
    GoldenMUERule("2026Q4", "practitioner", "99214", 1, 3),
    GoldenMUERule("2026Q4", "practitioner", "J0129", 4, 3),
    GoldenMUERule("2026Q4", "practitioner", "00100", 1, 1),
    # --- 2026Q4 hospital ---
    GoldenMUERule("2026Q4", "hospital", "97110", 2, 1),
    # --- 2026Q4 dme ---
    GoldenMUERule("2026Q4", "dme", "E0100", 1, 1),
    # --- 2027Q1 practitioner ---
    GoldenMUERule("2027Q1", "practitioner", "97110", 6, 1),
    GoldenMUERule("2027Q1", "practitioner", "97140", 4, 2),
)

GOLDEN_CUSTOM_RULES: tuple[GoldenCustomRule, ...] = (
    GoldenCustomRule(
        rule_id="CUSTOM-PTP-001",
        rule_type="PTP_PAIR",
        claim_setting="practitioner",
        effective_date=20261001,
        deletion_date=20271231,
        primary_code="99215",
        secondary_code="95115",
        modifier_indicator="0",
        description="Custom PTP disallowing 95115 with 99215",
    ),
    GoldenCustomRule(
        rule_id="CUSTOM-MUE-001",
        rule_type="MUE_LIMIT",
        claim_setting="practitioner",
        effective_date=20261001,
        deletion_date=20271231,
        primary_code="97530",
        mue_value=2,
        mai=1,
        description="Custom MUE capping 97530 at 2 units per line",
    ),
    GoldenCustomRule(
        rule_id="CUSTOM-MOD-001",
        rule_type="MODIFIER_REQUIRED",
        claim_setting="practitioner",
        effective_date=20261001,
        deletion_date=20271231,
        primary_code="27447",
        required_modifiers=("LT", "RT"),
        description="Custom rule requiring LT or RT on 27447",
    ),
    GoldenCustomRule(
        rule_id="CUSTOM-EXC-001",
        rule_type="CODE_EXCLUSION",
        claim_setting="practitioner",
        effective_date=20261001,
        deletion_date=20271231,
        primary_code="G0438",
        description="Custom exclusion denying G0438 during effective window",
    ),
)

GOLDEN_CASES: tuple[GoldenCase, ...] = (
    # ---- 1. PTP CCMI 0 (never bypassable) ----
    GoldenCase(
        case_id="PTP0-01",
        category="ptp_ccmi_0",
        description="CCMI 0 fires on col2 with no modifier",
        lines=(
            GoldenClaimLine("C001", 1, "B001", "P001", 20261010, "practitioner", "99213", 1),
            GoldenClaimLine("C001", 2, "B001", "P001", 20261010, "practitioner", "93000", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C001", 2, "93000", "99213"),),
    ),
    GoldenCase(
        case_id="PTP0-02",
        category="ptp_ccmi_0",
        description="CCMI 0 STILL fires even with modifier 59",
        lines=(
            GoldenClaimLine("C002", 1, "B002", "P001", 20261010, "practitioner", "99213", 1),
            GoldenClaimLine("C002", 2, "B002", "P001", 20261010, "practitioner", "93000", 1, ("59",)),
        ),
        expected_edits=(ExpectedEdit("PTP", "C002", 2, "93000", "99213"),),
    ),
    GoldenCase(
        case_id="PTP0-03",
        category="ptp_ccmi_0",
        description="CCMI 0 STILL fires even with modifier XE",
        lines=(
            GoldenClaimLine("C003", 1, "B003", "P001", 20261010, "practitioner", "99213", 1),
            GoldenClaimLine("C003", 2, "B003", "P001", 20261010, "practitioner", "93000", 1, ("XE",)),
        ),
        expected_edits=(ExpectedEdit("PTP", "C003", 2, "93000", "99213"),),
    ),
    GoldenCase(
        case_id="PTP0-04",
        category="ptp_ccmi_0",
        description="CCMI 0 fires on col2 even when col2 appears before col1",
        lines=(
            GoldenClaimLine("C004", 1, "B004", "P001", 20261010, "practitioner", "93000", 1),
            GoldenClaimLine("C004", 2, "B004", "P001", 20261010, "practitioner", "99213", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C004", 1, "93000", "99213"),),
    ),
    # ---- 2. PTP CCMI 1 without modifier ----
    GoldenCase(
        case_id="PTP1-NOMOD-01",
        category="ptp_ccmi_1_no_mod",
        description="CCMI 1 fires on col2 when no modifier is present",
        lines=(
            GoldenClaimLine("C005", 1, "B005", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C005", 2, "B005", "P001", 20261012, "practitioner", "29877", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C005", 2, "29877", "29881"),),
    ),
    # ---- 3. PTP CCMI 1 with official bypass modifiers ----
    GoldenCase(
        case_id="PTP1-BYP-59",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier 59",
        lines=(
            GoldenClaimLine("C006", 1, "B006", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C006", 2, "B006", "P001", 20261012, "practitioner", "29877", 1, ("59",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-BYP-XE",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier XE",
        lines=(
            GoldenClaimLine("C007", 1, "B007", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C007", 2, "B007", "P001", 20261012, "practitioner", "29877", 1, ("XE",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-BYP-XS",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier XS",
        lines=(
            GoldenClaimLine("C008", 1, "B008", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C008", 2, "B008", "P001", 20261012, "practitioner", "29877", 1, ("XS",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-BYP-XP",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier XP",
        lines=(
            GoldenClaimLine("C009", 1, "B009", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C009", 2, "B009", "P001", 20261012, "practitioner", "29877", 1, ("XP",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-BYP-XU",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier XU",
        lines=(
            GoldenClaimLine("C010", 1, "B010", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C010", 2, "B010", "P001", 20261012, "practitioner", "29877", 1, ("XU",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-BYP-25",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier 25",
        lines=(
            GoldenClaimLine("C011", 1, "B011", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C011", 2, "B011", "P001", 20261012, "practitioner", "29877", 1, ("25",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-BYP-LT",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier LT",
        lines=(
            GoldenClaimLine("C012", 1, "B012", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C012", 2, "B012", "P001", 20261012, "practitioner", "29877", 1, ("LT",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-BYP-RT",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed by modifier RT",
        lines=(
            GoldenClaimLine("C013", 1, "B013", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C013", 2, "B013", "P001", 20261012, "practitioner", "29877", 1, ("RT",)),
        ),
        expected_edits=(),
    ),
    # ---- 4. PTP CCMI 1 with NON-bypass modifiers (MUST still fire!) ----
    GoldenCase(
        case_id="PTP1-NONBYP-22",
        category="ptp_ccmi_1_non_bypass",
        description="CCMI 1 STILL fires with non-bypass modifier 22",
        lines=(
            GoldenClaimLine("C014", 1, "B014", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C014", 2, "B014", "P001", 20261012, "practitioner", "29877", 1, ("22",)),
        ),
        expected_edits=(ExpectedEdit("PTP", "C014", 2, "29877", "29881"),),
    ),
    GoldenCase(
        case_id="PTP1-NONBYP-26",
        category="ptp_ccmi_1_non_bypass",
        description="CCMI 1 STILL fires with non-bypass modifier 26",
        lines=(
            GoldenClaimLine("C015", 1, "B015", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C015", 2, "B015", "P001", 20261012, "practitioner", "29877", 1, ("26",)),
        ),
        expected_edits=(ExpectedEdit("PTP", "C015", 2, "29877", "29881"),),
    ),
    GoldenCase(
        case_id="PTP1-NONBYP-TC",
        category="ptp_ccmi_1_non_bypass",
        description="CCMI 1 STILL fires with non-bypass modifier TC",
        lines=(
            GoldenClaimLine("C016", 1, "B016", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C016", 2, "B016", "P001", 20261012, "practitioner", "29877", 1, ("TC",)),
        ),
        expected_edits=(ExpectedEdit("PTP", "C016", 2, "29877", "29881"),),
    ),
    GoldenCase(
        case_id="PTP1-MIXED-MOD",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed when non-bypass 22 is paired with bypass 59",
        lines=(
            GoldenClaimLine("C017", 1, "B017", "P001", 20261012, "practitioner", "29881", 1),
            GoldenClaimLine("C017", 2, "B017", "P001", 20261012, "practitioner", "29877", 1, ("22", "59")),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="PTP1-COL1-BYPASS-25",
        category="ptp_ccmi_1_bypass",
        description="CCMI 1 suppressed when official bypass modifier 25 is on Col1 line",
        lines=(
            GoldenClaimLine("C017B", 1, "B017B", "P001", 20261012, "practitioner", "29881", 1, ("25",)),
            GoldenClaimLine("C017B", 2, "B017B", "P001", 20261012, "practitioner", "29877", 1),
        ),
        expected_edits=(),
    ),
    # ---- 5. PTP CCMI 9 (not applicable) ----
    GoldenCase(
        case_id="PTP9-01",
        category="ptp_ccmi_9",
        description="CCMI 9 never fires even without modifiers",
        lines=(
            GoldenClaimLine("C018", 1, "B018", "P001", 20261015, "practitioner", "10060", 1),
            GoldenClaimLine("C018", 2, "B018", "P001", 20261015, "practitioner", "10061", 1),
        ),
        expected_edits=(),
    ),
    # ---- 6. Row-level effective_date / deletion_date boundaries ----
    GoldenCase(
        case_id="DATE-BEFORE-EFF",
        category="date_boundary",
        description="DOS 20261014 is before effective_date 20261015 -> clean",
        lines=(
            GoldenClaimLine("C019", 1, "B019", "P001", 20261014, "practitioner", "45378", 1),
            GoldenClaimLine("C019", 2, "B019", "P001", 20261014, "practitioner", "45380", 1),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="DATE-ON-EFF",
        category="date_boundary",
        description="DOS 20261015 equals effective_date -> fires",
        lines=(
            GoldenClaimLine("C020", 1, "B020", "P001", 20261015, "practitioner", "45378", 1),
            GoldenClaimLine("C020", 2, "B020", "P001", 20261015, "practitioner", "45380", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C020", 2, "45380", "45378"),),
    ),
    GoldenCase(
        case_id="DATE-ON-DEL",
        category="date_boundary",
        description="DOS 20261115 equals deletion_date -> fires (inclusive)",
        lines=(
            GoldenClaimLine("C021", 1, "B021", "P001", 20261115, "practitioner", "45378", 1),
            GoldenClaimLine("C021", 2, "B021", "P001", 20261115, "practitioner", "45380", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C021", 2, "45380", "45378"),),
    ),
    GoldenCase(
        case_id="DATE-AFTER-DEL",
        category="date_boundary",
        description="DOS 20261116 is after deletion_date 20261115 -> clean",
        lines=(
            GoldenClaimLine("C022", 1, "B022", "P001", 20261116, "practitioner", "45378", 1),
            GoldenClaimLine("C022", 2, "B022", "P001", 20261116, "practitioner", "45380", 1),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="DATE-SENTINEL",
        category="date_boundary",
        description="Row with deletion_date sentinel 99991231 remains active",
        lines=(
            GoldenClaimLine("C023", 1, "B023", "P001", 20261231, "practitioner", "36415", 1),
            GoldenClaimLine("C023", 2, "B023", "P001", 20261231, "practitioner", "36416", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C023", 2, "36416", "36415"),),
    ),
    # ---- 7. Leading-zero 5-char codes ----
    GoldenCase(
        case_id="LEADZERO-PTP0",
        category="leading_zero",
        description="Leading-zero code pair 00100/00102 CCMI 0 fires preserving zeros",
        lines=(
            GoldenClaimLine("C024", 1, "B024", "P001", 20261020, "practitioner", "00100", 1),
            GoldenClaimLine("C024", 2, "B024", "P001", 20261020, "practitioner", "00102", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C024", 2, "00102", "00100"),),
    ),
    GoldenCase(
        case_id="LEADZERO-PTP1-BYP",
        category="leading_zero",
        description="Leading-zero code pair 00100/00103 CCMI 1 suppressed with XU",
        lines=(
            GoldenClaimLine("C025", 1, "B025", "P001", 20261020, "practitioner", "00100", 1),
            GoldenClaimLine("C025", 2, "B025", "P001", 20261020, "practitioner", "00103", 1, ("XU",)),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="LEADZERO-MUE",
        category="leading_zero",
        description="Leading-zero code 00100 exceeds MUE MAI 1 limit of 1",
        lines=(
            GoldenClaimLine("C026", 1, "B026", "P001", 20261020, "practitioner", "00100", 2),
        ),
        expected_edits=(ExpectedEdit("MUE", "C026", 1, "00100", "00100"),),
    ),
    # ---- 8. MUE MAI 1 (per-line check) ----
    GoldenCase(
        case_id="MUE1-CLEAN-MULTILINE",
        category="mue_mai_1",
        description="MAI 1: two lines each at limit (4 units each, total 8) -> clean",
        lines=(
            GoldenClaimLine("C027", 1, "B027", "P001", 20261022, "practitioner", "97110", 4),
            GoldenClaimLine("C027", 2, "B027", "P001", 20261022, "practitioner", "97110", 4),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="MUE1-OVER",
        category="mue_mai_1",
        description="MAI 1: single line at 5 units exceeds limit 4 -> fires",
        lines=(
            GoldenClaimLine("C028", 1, "B028", "P001", 20261022, "practitioner", "97110", 5),
        ),
        expected_edits=(ExpectedEdit("MUE", "C028", 1, "97110", "97110"),),
    ),
    # ---- 9. MUE MAI 2 (DOS aggregation same claim & cross-claim) ----
    GoldenCase(
        case_id="MUE2-SAME-CLAIM",
        category="mue_mai_2",
        description="MAI 2: two lines on same claim summing to 3 > limit 2 -> fires",
        lines=(
            GoldenClaimLine("C029", 1, "B029", "P001", 20261025, "practitioner", "97140", 1),
            GoldenClaimLine("C029", 2, "B029", "P001", 20261025, "practitioner", "97140", 2),
        ),
        expected_edits=(ExpectedEdit("MUE", "C029", 2, "97140", "97140"),),
    ),
    GoldenCase(
        case_id="MUE2-CROSS-CLAIM",
        category="mue_mai_2",
        description="MAI 2: two separate claims same bene/provider/code/DOS sum to 2 > limit 1 -> fires",
        lines=(
            GoldenClaimLine("C030A", 1, "B030", "P002", 20261025, "practitioner", "99213", 1),
            GoldenClaimLine("C030B", 1, "B030", "P002", 20261025, "practitioner", "99213", 1),
        ),
        expected_edits=(ExpectedEdit("MUE", "C030B", 1, "99213", "99213"),),
    ),
    GoldenCase(
        case_id="MUE2-DIFF-PROVIDER-CLEAN",
        category="mue_mai_2",
        description="MAI 2: separate providers on same DOS do not aggregate -> clean",
        lines=(
            GoldenClaimLine("C031A", 1, "B031", "P001", 20261025, "practitioner", "99213", 1),
            GoldenClaimLine("C031B", 1, "B031", "P002", 20261025, "practitioner", "99213", 1),
        ),
        expected_edits=(),
    ),
    # ---- 10. MUE MAI 3 (DOS aggregation) ----
    GoldenCase(
        case_id="MUE3-SAME-CLAIM",
        category="mue_mai_3",
        description="MAI 3: two lines summing to 6 > limit 4 -> fires",
        lines=(
            GoldenClaimLine("C032", 1, "B032", "P001", 20261028, "practitioner", "J0129", 3),
            GoldenClaimLine("C032", 2, "B032", "P001", 20261028, "practitioner", "J0129", 3),
        ),
        expected_edits=(ExpectedEdit("MUE", "C032", 2, "J0129", "J0129"),),
    ),
    GoldenCase(
        case_id="MUE3-CROSS-CLAIM",
        category="mue_mai_3",
        description="MAI 3: cross-claim same bene/provider/code/DOS sums to 2 > limit 1 -> fires",
        lines=(
            GoldenClaimLine("C033A", 1, "B033", "P003", 20261028, "practitioner", "99214", 1),
            GoldenClaimLine("C033B", 1, "B033", "P003", 20261028, "practitioner", "99214", 1),
        ),
        expected_edits=(ExpectedEdit("MUE", "C033B", 1, "99214", "99214"),),
    ),
    # ---- 11. Setting isolation ----
    GoldenCase(
        case_id="SET-HOSP-ONLY-CLEAN-PRAC",
        category="setting_isolation",
        description="Hospital-only PTP pair 71045/71046 is clean in practitioner",
        lines=(
            GoldenClaimLine("C034", 1, "B034", "P001", 20261101, "practitioner", "71045", 1),
            GoldenClaimLine("C034", 2, "B034", "P001", 20261101, "practitioner", "71046", 1),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="SET-HOSP-ONLY-FIRES-HOSP",
        category="setting_isolation",
        description="Hospital-only PTP pair 71045/71046 fires in hospital",
        lines=(
            GoldenClaimLine("C035", 1, "B035", "P001", 20261101, "hospital", "71045", 1),
            GoldenClaimLine("C035", 2, "B035", "P001", 20261101, "hospital", "71046", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C035", 2, "71046", "71045"),),
    ),
    GoldenCase(
        case_id="SET-MUE-HOSP-STRICTER",
        category="setting_isolation",
        description="97110 with 3 units is clean in practitioner (cap 4) but fires in hospital (cap 2)",
        lines=(
            GoldenClaimLine("C036A", 1, "B036", "P001", 20261101, "practitioner", "97110", 3),
            GoldenClaimLine("C036B", 1, "B036", "P001", 20261101, "hospital", "97110", 3),
        ),
        expected_edits=(ExpectedEdit("MUE", "C036B", 1, "97110", "97110"),),
    ),
    GoldenCase(
        case_id="SET-DME-FIRES",
        category="setting_isolation",
        description="DME setting evaluates DME PTP pair E0100/E0105",
        lines=(
            GoldenClaimLine("C037", 1, "B037", "P001", 20261101, "dme", "E0100", 1),
            GoldenClaimLine("C037", 2, "B037", "P001", 20261101, "dme", "E0105", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C037", 2, "E0105", "E0100"),),
    ),
    # ---- 12. Temporal DOS quarter routing (2026Q4 vs 2027Q1) ----
    GoldenCase(
        case_id="TEMP-2026Q4-NO-NEW-PAIR",
        category="temporal_routing",
        description="99214/96372 only exists in 2027Q1 -> clean on 20261231",
        lines=(
            GoldenClaimLine("C038A", 1, "B038", "P001", 20261231, "practitioner", "99214", 1),
            GoldenClaimLine("C038A", 2, "B038", "P001", 20261231, "practitioner", "96372", 1),
        ),
        expected_edits=(),
    ),
    GoldenCase(
        case_id="TEMP-2027Q1-NEW-PAIR-FIRES",
        category="temporal_routing",
        description="99214/96372 added in 2027Q1 -> fires on 20270101",
        lines=(
            GoldenClaimLine("C038B", 1, "B038", "P001", 20270101, "practitioner", "99214", 1),
            GoldenClaimLine("C038B", 2, "B038", "P001", 20270101, "practitioner", "96372", 1),
        ),
        expected_edits=(ExpectedEdit("PTP", "C038B", 2, "96372", "99214"),),
    ),
    GoldenCase(
        case_id="TEMP-2027Q1-RELAXED-MUE",
        category="temporal_routing",
        description="97110 with 5 units fires in 2026Q4 (cap 4) and is clean in 2027Q1 (cap 6)",
        lines=(
            GoldenClaimLine("C039A", 1, "B039", "P001", 20261215, "practitioner", "97110", 5),
            GoldenClaimLine("C039B", 1, "B039", "P001", 20270115, "practitioner", "97110", 5),
        ),
        expected_edits=(ExpectedEdit("MUE", "C039A", 1, "97110", "97110"),),
    ),
    # ---- 13. Custom rules ----
    GoldenCase(
        case_id="CUSTOM-PTP-PAIR",
        category="custom_rules",
        description="Custom PTP_PAIR fires on 95115 when paired with 99215",
        lines=(
            GoldenClaimLine("C040", 1, "B040", "P001", 20261110, "practitioner", "99215", 1),
            GoldenClaimLine("C040", 2, "B040", "P001", 20261110, "practitioner", "95115", 1),
        ),
        expected_edits=(ExpectedEdit("CUSTOM", "C040", 2, "95115", "CUSTOM-PTP-001"),),
        include_custom_rules=True,
    ),
    GoldenCase(
        case_id="CUSTOM-MUE-LIMIT",
        category="custom_rules",
        description="Custom MUE_LIMIT fires on 97530 when units 3 > 2",
        lines=(
            GoldenClaimLine("C041", 1, "B041", "P001", 20261110, "practitioner", "97530", 3),
        ),
        expected_edits=(ExpectedEdit("CUSTOM", "C041", 1, "97530", "CUSTOM-MUE-001"),),
        include_custom_rules=True,
    ),
    GoldenCase(
        case_id="CUSTOM-MOD-REQ-FIRES",
        category="custom_rules",
        description="Custom MODIFIER_REQUIRED fires on 27447 without LT or RT",
        lines=(
            GoldenClaimLine("C042", 1, "B042", "P001", 20261110, "practitioner", "27447", 1),
        ),
        expected_edits=(ExpectedEdit("CUSTOM", "C042", 1, "27447", "CUSTOM-MOD-001"),),
        include_custom_rules=True,
    ),
    GoldenCase(
        case_id="CUSTOM-MOD-REQ-CLEAN",
        category="custom_rules",
        description="Custom MODIFIER_REQUIRED clean on 27447 with RT",
        lines=(
            GoldenClaimLine("C043", 1, "B043", "P001", 20261110, "practitioner", "27447", 1, ("RT",)),
        ),
        expected_edits=(),
        include_custom_rules=True,
    ),
    GoldenCase(
        case_id="CUSTOM-CODE-EXCLUSION",
        category="custom_rules",
        description="Custom CODE_EXCLUSION fires on G0438 during effective window",
        lines=(
            GoldenClaimLine("C044", 1, "B044", "P001", 20261110, "practitioner", "G0438", 1),
            GoldenClaimLine("C044", 2, "B044", "P001", 20261110, "practitioner", "99385", 1),
        ),
        expected_edits=(ExpectedEdit("CUSTOM", "C044", 1, "G0438", "CUSTOM-EXC-001"),),
        include_custom_rules=True,
    ),
)
