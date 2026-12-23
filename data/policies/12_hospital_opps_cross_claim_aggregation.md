---
doc_id: POL-HOSP-012
title: Hospital OPPS — Cross-Claim Aggregation, G-Codes, and Outpatient Bundling
section: OPPS Packaging and Facility PTP/MUE Adjudication
payer: medicare
claim_setting: hospital
effective_quarter: 2026Q4
keywords: hospital, OPPS, G0463, G0438, cross-claim, packaging, outpatient, facility, MUE, MAI 2, MAI 3
---

# Hospital OPPS: Cross-Claim Aggregation and Packaging

Hospital outpatient claims are adjudicated against the **`hospital` OPPS** NCCI PTP (`ccioph`) and MUE tables. Facility edits differ substantially from practitioner Part B (`ccipra`) edits due to OPPS APC packaging policies.

## Setting Isolation Requirement

Never evaluate a `hospital` outpatient claim against `practitioner` PTP or MUE tables. Codes such as HCPCS `G0463`, observation services, and packaged laboratory tests follow distinct OPPS rules.

## Cross-Claim Date-of-Service Aggregation

When a hospital submits separate outpatient claim IDs (for example, one claim for the emergency department and another for outpatient radiology) for the same beneficiary, same facility provider ID, same HCPCS code, and same DOS:
- **`MAI = 2` and `MAI = 3` MUE limits sum units across all separate claims.**
- Exceeding the daily cap triggers a single DOS-level MUE denial for the aggregated group.

## Packaged Ancillary Services

Routine supplies, venipuncture, local anesthesia, and packaged clinical lab tests performed during an outpatient encounter are generally bundled into the primary APC payment unless an official NCCI bypass modifier is clinically warranted under `CCMI = 1`.
