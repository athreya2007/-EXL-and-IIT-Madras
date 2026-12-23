---
doc_id: POL-NCCI-TMP-005
title: 2026Q4 to 2027Q1 Temporal Versioning and Effective/Deletion Date Rules
section: Chapter I — Quarterly Update Lifecycle and Retroactive Claims
payer: medicare
claim_setting: all
effective_quarter: 2027Q1
keywords: 2026Q4, 2027Q1, v323r0, v330r0, effective_date, deletion_date, 99991231, temporal routing, DOS, hot reload
---

# Temporal Versioning: 2026Q4 (v323r0) vs 2027Q1 (v330r0)

CMS releases quarterly NCCI PTP and MUE table updates. Each claim line must be adjudicated strictly against the CMS table version in effect on the line's **Date of Service (DOS)** — never simply the latest loaded table version.

## Table Version Mapping

- **`2026Q4` (`v323r0`):** Effective for dates of service `20261001` through `20261231`.
- **`2027Q1` (`v330r0`):** Effective for dates of service `20270101` through `20270331`.

## Row-Level Effective & Deletion Windows

Within any quarterly file, every PTP pair and MUE entry carries:
- `effective_date` (`YYYYMMDD` integer)
- `deletion_date` (`YYYYMMDD` integer; open/active entries use the sentinel **`99991231`** representing CMS `*`)

A rule applies if and only if:
```
effective_date <= claim_dos <= deletion_date
```

## Backdated and Mixed-Quarter Streams

During a live hot reload of `2027Q1` (`v330r0`), the engine retains all previously loaded quarters (`2026Q4` / `v323r0`) inside the immutable `CatalogSnapshot`. Consequently:
- A backdated claim with `DOS = 20261115` arriving after the `2027Q1` reload is still adjudicated against `2026Q4` (`v323r0`).
- A current claim with `DOS = 20270210` arriving in the same batch is adjudicated against `2027Q1` (`v330r0`).
- Zero claim lines are dropped or misrouted during the atomic pointer swap.
