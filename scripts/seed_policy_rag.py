"""Validate curated policy Markdown files in `data/policies/` and index into Policy RAG.

Usage:
    python scripts/seed_policy_rag.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_layer.policy_rag import (
    DEFAULT_POLICIES_DIR,
    DEFAULT_QDRANT_PATH,
    PolicyRAGStore,
    load_policy_chunks,
)


def main() -> int:
    policies_dir = ROOT / DEFAULT_POLICIES_DIR
    qdrant_path = ROOT / DEFAULT_QDRANT_PATH

    if not policies_dir.exists():
        print(f"ERROR: Policies directory not found: {policies_dir}", file=sys.stderr)
        return 1

    md_files = sorted(policies_dir.glob("*.md"))
    if len(md_files) < 12:
        print(
            f"ERROR: Expected 12-15 curated policy .md files, found {len(md_files)} in {policies_dir}",
            file=sys.stderr,
        )
        return 1

    chunks = load_policy_chunks(policies_dir)
    if not chunks:
        print("ERROR: Parsed 0 policy chunks from Markdown files.", file=sys.stderr)
        return 1

    store = PolicyRAGStore(policies_dir=policies_dir, qdrant_path=qdrant_path)
    result = store.index_policies(force_recreate=True)
    print(json.dumps(result, indent=2))

    # Smoke-test a representative filtered retrieval query
    hits = store.search(
        "CCMI 1 non-bypass modifier 26 anesthesia 00100",
        top_k=3,
        claim_setting="practitioner",
        payer="medicare",
        effective_quarter="2026Q4",
    )
    print(f"\nSmoke query returned {len(hits)} citation(s):")
    for h in hits:
        print(f"  - {h.doc_id} [{h.claim_setting}/{h.payer}/{h.effective_quarter}] score={h.score}: {h.section}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
