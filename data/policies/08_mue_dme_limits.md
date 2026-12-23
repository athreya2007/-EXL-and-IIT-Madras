---
doc_id: POL-MUE-008
title: DMEPOS MUE Limits and Durable Medical Equipment Caps
section: DME MAC Policy — Common HCPCS Equipment and Supply Limits
payer: medicare
claim_setting: dme
effective_quarter: 2026Q4
keywords: DME, DMEPOS, E0601, A4253, E0470, K0001, L1832, CPAP, blood glucose test strips, wheelchair, orthotics, units
---

# Durable Medical Equipment, Prosthetics, Orthotics, and Supplies (DMEPOS) MUE Limits

DMEPOS claims are adjudicated against the dedicated **`dme`** MUE table, separate from `practitioner` and `hospital` OPPS tables.

## Key Reference HCPCS DME Codes

- **`E0601`** (Continuous Positive Airway Pressure — CPAP device): Typically capped at `1` unit per DOS / rental period under MAI 2.
- **`E0470`** (Respiratory Assist Device, bi-level without backup rate): Capped at `1` unit under MAI 2.
- **`K0001`** (Standard Wheelchair): Capped at `1` unit under MAI 2.
- **`L1832`** (Knee Orthosis, adjustable flexion/extension joint): Typically capped at `1` unit per knee / `2` bilateral under MAI 3 depending on laterality.
- **`A4253`** (Blood Glucose Test Strips, per box of 50): Higher supply quantity caps reflecting insulin-treated vs non-insulin-treated patient utilization limits (typically MAI 3).

## Verification Rules

1. Always isolate DME claims to `claim_setting = "dme"`.
2. Verify rental vs purchase modifiers (`RR`, `NU`) during manual appeal review.
3. For supply codes like `A4253`, confirm cross-claim DOS totals against the beneficiary's documented testing frequency and physician order.
