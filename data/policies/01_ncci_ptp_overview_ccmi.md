---
doc_id: POL-NCCI-PTP-001
title: Medicare NCCI PTP Manual — Overview and CCMI Indicators (0, 1, 9)
section: Chapter I — General Correct Coding Policies (PTP Edits)
payer: medicare
claim_setting: all
effective_quarter: 2026Q4
keywords: PTP, CCMI, 0, 1, 9, modifier indicator, Column 1, Column 2, unbundling, comprehensive code, component code
---

# Medicare NCCI Procedure-to-Procedure (PTP) Edit Overview

The CMS National Correct Coding Initiative (NCCI) Procedure-to-Procedure (PTP) edits prevent improper payment when incorrect code combinations are reported together for the same beneficiary on the same date of service (DOS) by the same billing provider or rendering setting.

## Column 1 / Column 2 Structure

Each PTP edit pair consists of:
- **Column 1 Code (Comprehensive Code):** The primary, more extensive, or payable procedure code.
- **Column 2 Code (Component Code):** The bundled, mutually exclusive, or component procedure code that is generally not separately payable when billed with Column 1.

When a PTP edit fires, the **Column 2** claim line is denied or flagged for audit.

## Correct Coding Modifier Indicators (CCMI)

Every PTP edit carries a single-digit modifier indicator:

- **CCMI = 0 (Not Allowed):** An NCCI-associated modifier is **never** permitted to bypass the edit. Even if the Column 2 line carries modifier `59`, `XE`, `XS`, `XP`, `XU`, `25`, `LT`, or `RT`, the edit MUST fire and deny the Column 2 code.
- **CCMI = 1 (Allowed with Bypass Modifier):** An NCCI-associated bypass modifier **may** be used to override the edit when clinical documentation supports a distinct, separate encounter, anatomic site, structure, or non-overlapping service. Without a valid bypass modifier, the Column 2 line is denied.
- **CCMI = 9 (Not Applicable):** The edit has been deleted or is not applicable for adjudication. No edit fires for CCMI 9 rows regardless of modifiers or dates.

## Adjudication Priority

1. Verify claim setting isolation (`practitioner` PTP tables apply only to Part B practitioner claims; `hospital` OPPS PTP tables apply only to outpatient hospital claims).
2. Confirm the claim DOS falls within the row-level effective window: `effective_date <= claim_dos <= deletion_date`.
3. Skip `CCMI = 9`.
4. Fire unconditionally on `CCMI = 0`.
5. On `CCMI = 1`, check whether the Column 2 line carries at least one of the 44 official NCCI-associated bypass modifiers. If absent, fire the edit.
