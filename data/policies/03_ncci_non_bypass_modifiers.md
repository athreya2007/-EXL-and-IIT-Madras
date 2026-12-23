---
doc_id: POL-NCCI-MOD-003
title: Non-Bypass Modifiers (22, 26, TC) and Improper Unbundling
section: Chapter I, Section E — Modifiers That Do Not Bypass PTP Edits
payer: medicare
claim_setting: all
effective_quarter: 2026Q4
keywords: non-bypass, modifier 22, modifier 26, modifier TC, CCMI 1, increased procedural services, professional component, technical component
---

# Non-Bypass Modifiers (22, 26, TC)

Not all CPT/HCPCS modifiers are recognized as NCCI-associated bypass modifiers. Specifically, **modifiers `22`, `26`, and `TC` are explicitly excluded** from the official NCCI bypass modifier set and **never suppress a PTP edit** even when `CCMI = 1`.

## Why These Modifiers Do Not Bypass Edits

- **Modifier `22` (Increased Procedural Services):** Indicates that the work required to provide a service was substantially greater than typically required. It modifies reimbursement intensity, not whether a Column 2 code is distinct or separately payable from a Column 1 code.
- **Modifier `26` (Professional Component):** Identifies the physician's interpretive or supervisory component of a diagnostic test. A bundled component test remains bundled regardless of whether the professional portion is billed separately.
- **Modifier `TC` (Technical Component):** Identifies the equipment, supplies, and technician portion of a diagnostic test. It does not establish a separate encounter, anatomic site, or distinct structure.

## Auditing Rule

If a claim line submits a `CCMI = 1` Column 2 code carrying only `22`, `26`, `TC`, or any other non-bypass modifier (without at least one of the 44 official bypass modifiers), the deterministic engine **MUST fire the PTP edit** and cite the non-bypass modifier status in the audit explanation.
