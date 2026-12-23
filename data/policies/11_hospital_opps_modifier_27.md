---
doc_id: POL-HOSP-011
title: Hospital OPPS — Modifier 27 for Multiple Outpatient E/M Encounters
section: Outpatient Prospective Payment System (OPPS) — Clinic and ED Visits
payer: medicare
claim_setting: hospital
effective_quarter: 2026Q4
keywords: hospital, OPPS, modifier 27, multiple encounters, emergency department, clinic visit, outpatient, G0463, CCMI 1
---

# Hospital OPPS: Modifier 27 (Multiple Outpatient Hospital E/M Encounters)

Hospital outpatient departments (HOPDs) and emergency departments report facility E/M services under OPPS using codes such as `G0463` (hospital outpatient clinic visit) and emergency department codes (`99281`–`99285`).

## Proper Use of Modifier 27

- **Modifier `27`** is an **official NCCI-associated bypass modifier** exclusively for **hospital outpatient facility** reporting (it is not valid for Part B practitioner claims).
- Use modifier `27` on the second and subsequent E/M codes when a beneficiary has **multiple distinct hospital outpatient encounters** on the same DOS (e.g., a scheduled cardiology clinic visit in the morning followed by an unrelated emergency department visit in the evening).

## Documentation & Audit Expectations

- Medical records must show distinct arrival/departure times, separate clinical assessments, and separate hospital departments/clinics (or separate emergency events).
- Modifier `27` does **not** bypass `CCMI = 0` PTP edits.
- For `CCMI = 1` pairs in `claim_setting = "hospital"`, modifier `27` suppresses the PTP edit when properly attached.
