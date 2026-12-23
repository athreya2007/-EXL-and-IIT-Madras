---
doc_id: POL-MUE-007
title: Medicare MUE MAI 2 and MAI 3 — Cross-Claim Date-of-Service (DOS) Aggregation
section: MUE Program — Date-of-Service Adjudication Indicators (MAI 2 & MAI 3)
payer: medicare
claim_setting: all
effective_quarter: 2026Q4
keywords: MUE, MAI 2, MAI 3, cross-claim, aggregation, date of service, DOS, absolute policy, clinical policy, total units
---

# MUE MAI 2 and MAI 3: Cross-Claim Date-of-Service Aggregation

Unlike MAI 1 (line-level), codes assigned **`MAI = 2`** or **`MAI = 3`** are adjudicated at the **Date of Service (DOS) level** across **all claim lines and separate claims** for the same beneficiary, same billing provider, same claim setting, and same DOS.

## Aggregation Key

All units are summed by:
```
(claim_setting, beneficiary_id, provider_id, hcpcs_code, dos)
```
If `sum(units) > mue_value`, the edit fires for the aggregated DOS group (even when every individual claim line is within `mue_value`).

## Distinction Between MAI 2 and MAI 3

- **MAI 2 (Absolute Date of Service Edit):** Based on statute, regulation, subregulatory guidance, or anatomical impossibility (e.g., removing more than one appendix or exceeding a statutory daily cap). Units exceeding `mue_value` are **not payable** and denials are almost never overturned on appeal.
- **MAI 3 (Clinical Date of Service Edit):** Based on clinical benchmarks, FDA labeling, and prescribing guidelines. Units exceeding `mue_value` are denied initially (`DENY` / `REVIEW`), but may be payable on appeal if extraordinary medical necessity is documented in the patient record.

## Audit Tip

Splitting a high-unit service across two separate claim IDs on the same DOS does **not** bypass MAI 2 or MAI 3 limits; cross-claim aggregation catches split-billing automatically.
