---
doc_id: POL-PRAC-010
title: Practitioner Part B — Anesthesia Codes (00100–01999) and Leading-Zero Preservation
section: Chapter II — Anesthesia Services
payer: medicare
claim_setting: practitioner
effective_quarter: 2026Q4
keywords: anesthesia, 00100, 01999, leading zero, 5-char, practitioner, CPT, bundling, pain management
---

# Anesthesia Services (CPT 00100–01999) and Leading-Zero Codes

All Medicare CPT/HCPCS codes are strictly **5-character alphanumeric strings**. Anesthesia CPT codes begin with leading zeros (`00100` through `01999`).

## Data Integrity Requirement

Stripping leading zeros (e.g., turning `"00100"` into `"100"`) breaks O(1) NCCI PTP and MUE dictionary lookups and causes silent **false negatives** where improper unbundling goes undetected. Every pipeline stage — ingestion, normalization, Parquet storage, engine evaluation, custom rule compilation, and RAG citation — MUST preserve exact 5-character zero-padded codes (e.g., `"00100"`, `"00400"`, `"01992"`).

## Core Anesthesia Bundling Policies

- Routine monitoring (ECG, pulse oximetry, blood pressure, capnography) is integral to the primary anesthesia service and is never separately billable.
- Moderate sedation codes (`99151`–`99157`) are generally bundled when billed with primary anesthesia codes.
- Multiple anesthesia codes performed during the same operative session are subject to NCCI PTP edits; only the primary (highest base unit) anesthesia code is typically reported for the session.
