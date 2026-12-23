"""Tests for Tier 2 Gemini-only AI layer, Policy RAG retrieval, and repo purity guards.

Verifies:
- Policy RAG indexing status, semantic/BM25 retrieval, citations, and metadata filtering
- ClaimsCopilotAgent.compile_nl_rule() offline deterministic fallback for all 4 rule types
- ClaimsCopilotAgent.investigate_claim() offline fallback returning APPROVE/REVIEW/DENY
- Zero langgraph / groq / crewai / autogen / google-generativeai imports anywhere in source
"""

from __future__ import annotations

import re
from pathlib import Path

from ai_layer.copilot_agent import ClaimsCopilotAgent, DEFAULT_GEMINI_MODEL
from ai_layer.policy_rag import PolicyRAGStore, get_default_rag_store
from contracts.schemas import ClaimLine, FiredEdit


REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIRS = ("contracts", "engine", "rules", "ai_layer", "api", "scripts", "benchmarks")


class TestPolicyRAG:
    def test_rag_index_and_status(self) -> None:
        store = get_default_rag_store()
        status = store.get_status()
        assert status["policy_file_count"] >= 12
        assert status["chunk_count"] >= 12
        assert status["backend"] in ("qdrant_gemini", "bm25_fallback")

    def test_rag_search_with_metadata_filters(self) -> None:
        store = PolicyRAGStore(policies_dir="data/policies", qdrant_path="data/qdrant_local")
        results = store.search(
            "non-bypass modifiers 22 26 TC PTP CCMI 1",
            top_k=4,
            payer="medicare",
        )
        assert len(results) >= 1
        top = results[0]
        assert top.doc_id
        assert top.title
        assert top.excerpt
        assert top.source_file

        # Filter by commercial_bcbs payer
        comm_results = store.search(
            "modifier 59 stricter review",
            top_k=3,
            payer="commercial_bcbs",
        )
        assert len(comm_results) >= 1
        for cite in comm_results:
            assert cite.payer in ("commercial_bcbs", "all")

        # Filter by hospital setting
        hosp_results = store.search(
            "modifier 27 hospital OPPS",
            top_k=3,
            claim_setting="hospital",
        )
        assert len(hosp_results) >= 1
        for cite in hosp_results:
            assert cite.claim_setting in ("hospital", "all")


class TestClaimsCopilotAgent:
    def test_default_model_not_retired(self) -> None:
        assert "2.5" not in DEFAULT_GEMINI_MODEL
        assert "2.0" not in DEFAULT_GEMINI_MODEL

    def test_compile_nl_rule_deterministic_all_types(self) -> None:
        agent = ClaimsCopilotAgent()

        r_ptp = agent.compile_nl_rule(
            "Bundle CPT 00100 with 00102 for practitioner claims with modifier indicator 0",
            prefer_gemini=False,
        )
        assert r_ptp.backend == "deterministic_fallback"
        assert r_ptp.is_valid, r_ptp.errors
        assert r_ptp.dsl.rule_type == "PTP_PAIR"
        assert r_ptp.dsl.col1_code == "00100"
        assert r_ptp.dsl.col2_code == "00102"
        assert r_ptp.dsl.modifier_indicator == 0

        r_mue = agent.compile_nl_rule(
            "Cap HCPCS 97110 at 4 units per day MAI 2 for practitioner",
            prefer_gemini=False,
        )
        assert r_mue.is_valid, r_mue.errors
        assert r_mue.dsl.rule_type == "MUE_LIMIT"
        assert r_mue.dsl.col1_code == "97110"
        assert r_mue.dsl.mue_value == 4

        r_mod = agent.compile_nl_rule(
            "Require modifier LT or RT on CPT 27447 for hospital claims",
            prefer_gemini=False,
        )
        assert r_mod.is_valid, r_mod.errors
        assert r_mod.dsl.rule_type == "MODIFIER_REQUIRED"
        assert r_mod.dsl.col1_code == "27447"

        r_exc = agent.compile_nl_rule(
            "Exclude HCPCS G0438 on practitioner claims",
            prefer_gemini=False,
        )
        assert r_exc.is_valid, r_exc.errors
        assert r_exc.dsl.rule_type == "CODE_EXCLUSION"
        assert r_exc.dsl.col1_code == "G0438"

    def test_investigate_claim_verdicts_and_citations(self) -> None:
        agent = ClaimsCopilotAgent()

        # 1. Clean encounter -> APPROVE
        clean_lines = [
            ClaimLine("CLM-OK", 1, "B1", "P1", "practitioner", 20261015, "99213", (), 1)
        ]
        rep_ok = agent.investigate_claim(clean_lines, [], payer="medicare", quarter="2026Q4")
        assert rep_ok.verdict == "APPROVE"
        assert rep_ok.backend in ("gemini", "deterministic_fallback")
        assert rep_ok.summary

        # 2. PTP CCMI 0 edit -> DENY with citations
        deny_lines = [
            ClaimLine("CLM-D", 1, "B2", "P1", "practitioner", 20261015, "99213", (), 1),
            ClaimLine("CLM-D", 2, "B2", "P1", "practitioner", 20261015, "93000", ("59",), 1),
        ]
        deny_edit = FiredEdit(
            claim_id="CLM-D",
            line_num=2,
            beneficiary_id="B2",
            provider_id="P1",
            claim_setting="practitioner",
            dos=20261015,
            quarter="2026Q4",
            hcpcs_code="93000",
            edit_type="PTP",
            rule_id="CMS-PTP-2026Q4-PRACTITIONER-99213-93000",
            cms_table_version="v323r0",
            action="DENY",
            severity="HIGH",
            explanation="CCMI 0 prevents bypass even with modifier 59.",
            paired_code="99213",
            modifier_indicator=0,
        )
        rep_deny = agent.investigate_claim(
            deny_lines, [deny_edit], payer="medicare", quarter="2026Q4"
        )
        assert rep_deny.verdict == "DENY"
        assert len(rep_deny.citations) >= 1
        assert len(rep_deny.recommended_actions) >= 1


class TestForbiddenImportsGuard:
    def test_no_langgraph_groq_or_legacy_sdk_imports(self) -> None:
        forbidden = re.compile(
            r"^\s*(?:from|import)\s+(langgraph|groq|crewai|autogen|google\.generativeai)\b",
            re.MULTILINE,
        )
        violations: list[str] = []
        for dirname in SOURCE_DIRS:
            root = REPO_ROOT / dirname
            if not root.exists():
                continue
            for py_file in root.rglob("*.py"):
                text = py_file.read_text(encoding="utf-8", errors="ignore")
                match = forbidden.search(text)
                if match:
                    violations.append(f"{py_file.relative_to(REPO_ROOT)}: {match.group(0).strip()}")
        assert not violations, f"Forbidden imports detected: {violations}"
