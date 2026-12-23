---
doc_id: POL-MUE-006
title: Medicare MUE Manual — Overview and MAI 1 Claim-Line Limits
section: MUE Program Background — Medically Unlikely Edit Adjudication Indicator 1
payer: medicare
claim_setting: all
effective_quarter: 2026Q4
keywords: MUE, MAI 1, claim line, unit limit, maximum units, Medically Unlikely Edit, per line
---

# Medically Unlikely Edits (MUE) — MAI 1 Claim-Line Policy

A Medically Unlikely Edit (MUE) defines the maximum units of service a provider would report under most circumstances for a single beneficiary on a single date of service (DOS).

## MUE Adjudication Indicator 1 (MAI 1 — Claim Line Edit)

When a code carries **`MAI = 1`**:
- Units are evaluated **independently on each claim line**.
- Two separate lines on the same claim (or across separate claims on the same DOS), each reporting units less than or equal to `mue_value`, **do NOT violate** an MAI 1 edit.
- A single claim line with `units > mue_value` **fires an MUE edit immediately**.

## Common Clinical Examples

- Bilateral procedures billed on separate lines with `LT` and `RT` modifiers when each line is within `mue_value`.
- Repeat diagnostic procedures performed at separate times on the same DOS where the line-level cap allows separate line reporting with appropriate distinct modifiers (e.g., `76`, `77`, `91`).

## Denial vs Medical Necessity Appeal

An MAI 1 denial may be appealed on redetermination with operative notes or diagnostic records demonstrating that the units on that individual claim line were medically necessary and actually rendered.
