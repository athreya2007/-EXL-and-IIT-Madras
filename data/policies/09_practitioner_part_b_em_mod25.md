---
doc_id: POL-PRAC-009
title: Practitioner Part B — E/M Services with Modifier 25 and Modifier 57
section: Chapter XI — Medicine and Evaluation & Management Services
payer: medicare
claim_setting: practitioner
effective_quarter: 2026Q4
keywords: practitioner, Part B, E/M, 99213, 99214, modifier 25, modifier 57, global surgery, minor procedure, major procedure
---

# Practitioner Part B: E/M Services with Modifiers 25 and 57

Evaluation and Management (E/M) codes (`99202`–`99215`) are frequently paired with procedural codes in Part B practitioner claims. Under NCCI policy, the global surgical package includes routine pre-procedure evaluation.

## Modifier 25 (Minor Procedures — 0- or 10-Day Global Period)

When an E/M service is performed on the **same DOS** as a minor procedure with a `CCMI = 1` PTP edit:
- Append **Modifier `25`** to the E/M service code (or as recognized on the paired line) **only** when the E/M service is **significant and separately identifiable** from the usual preoperative and postoperative work of the procedure.
- A separate ICD-10-CM diagnosis is helpful but not strictly required if the progress note clearly documents a distinct medical decision-making process.

## Modifier 57 (Major Procedures — 90-Day Global Period)

- Append **Modifier `57`** to the E/M service that resulted in the **initial decision to perform major surgery** on the same day or day before surgery.

## Audit Outcome

If a `CCMI = 1` E/M + procedure pair lacks modifier `25`, `57`, or another official bypass modifier, the deterministic engine fires a PTP denial. Claims with unsupported modifier `25` usage patterns are recommended for documentation `REVIEW`.
