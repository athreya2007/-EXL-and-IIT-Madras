---
doc_id: POL-NCCI-MOD-004
title: Separate Encounter, Site, Structure, and Practitioner (59 vs XE/XS/XP/XU)
section: Chapter I, Section E.2 — Modifier 59 and X{EPSU} Subsets
payer: medicare
claim_setting: all
effective_quarter: 2026Q4
keywords: modifier 59, XE, XS, XP, XU, separate encounter, separate structure, separate practitioner, unusual non-overlapping, documentation
---

# Modifier 59 and X{EPSU} Subset Modifiers

CMS established the **X{EPSU}** modifiers to provide greater specificity than modifier `59` when reporting distinct services on the same date of service for `CCMI = 1` PTP edits.

## Preferred Specificity Order

1. **`XE` (Separate Encounter):** A service that is distinct because it occurred during a separate patient encounter on the same DOS (e.g., morning office visit followed by an unrelated afternoon procedure).
2. **`XS` (Separate Structure):** A service performed on a separate organ or anatomic structure (e.g., lesion biopsy on left shoulder and separate excision on right thigh when laterality modifiers are insufficient).
3. **`XP` (Separate Practitioner):** A service performed by a different practitioner than the provider who performed the primary service.
4. **`XU` (Unusual Non-Overlapping Service):** A service that does not overlap the usual components of the main service.
5. **`59` (Distinct Procedural Service):** Use only when no more descriptive X{EPSU} or anatomic modifier applies.

## Audit Review Triggers

- Claims using modifier `59` repeatedly on high-volume PTP pairs without supporting operative notes are elevated to `REVIEW` for potential unbundling.
- If a bypass modifier is paired with a `CCMI = 0` edit, the claim line is denied automatically (`DENY`) because no modifier can ever override a `CCMI = 0` edit.
