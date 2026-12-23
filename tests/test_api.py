"""FastAPI TestClient integration tests across all ClaimsAI endpoints.

Covers:
- GET /health, GET /api/status, GET /api/analytics
- POST /api/reload/{quarter} (invalid format guard)
- POST /api/claims/evaluate, POST /api/investigate
- GET /api/rag/status, POST /api/rag/reindex, POST /api/rag/search
- Full /api/rules/* lifecycle (compile, check-conflicts, create, publish, list,
  update, history, diff, rollback, simulate)
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as api_main
from engine.catalog import HotReloadManager, QuarterTables
from engine.stream_runner import StreamEvaluator
from rules.repository import RuleRepository


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    temp_db = tmp_path / "api_test_rules.db"
    test_repo = RuleRepository(db_path=temp_db)
    test_manager = HotReloadManager(auto_load=False)

    qt_2026q4 = QuarterTables(
        quarter="2026Q4",
        version="v323r0",
        ptp={
            "practitioner": {
                ("99213", "93000"): ((20200101, 99991231, 0),),
                ("29881", "29877"): ((20200101, 99991231, 1),),
                ("00100", "00102"): ((20200101, 99991231, 0),),
            }
        },
        mue={
            "practitioner": {
                "97110": (4, 1),
                "97140": (2, 2),
            }
        },
        ptp_row_count=3,
        mue_row_count=2,
    )
    test_manager.register_quarter_tables(qt_2026q4)

    monkeypatch.setattr(api_main, "repository", test_repo)
    monkeypatch.setattr(api_main, "manager", test_manager)
    monkeypatch.setattr(api_main, "evaluator", StreamEvaluator(test_manager))
    monkeypatch.setattr(api_main, "NCCI_DIR", tmp_path / "no_ncci")

    with TestClient(api_main.app) as tc:
        yield tc


def test_health_status_and_analytics(client: TestClient) -> None:
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"
    assert "2026Q4" in r_health.json()["loaded_quarters"]

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    status = r_status.json()
    assert status["status"] == "ok"
    assert status["snapshot_version"] >= 1
    assert status["active_rule_count"] == 0

    r_analytics = client.get("/api/analytics")
    assert r_analytics.status_code == 200
    analytics = r_analytics.json()
    assert "rag_status" in analytics
    assert "rule_counts" in analytics


def test_rag_endpoints(client: TestClient) -> None:
    r_status = client.get("/api/rag/status")
    assert r_status.status_code == 200
    assert r_status.json()["policy_file_count"] >= 12

    r_reindex = client.post("/api/rag/reindex", json={"force_recreate": False})
    assert r_reindex.status_code == 200

    r_search = client.post(
        "/api/rag/search",
        json={
            "query": "modifier 59 bypass commercial payer",
            "top_k": 3,
            "payer": "commercial_bcbs",
        },
    )
    assert r_search.status_code == 200
    body = r_search.json()
    assert len(body["citations"]) >= 1


def test_evaluate_claims_and_investigate_copilot(client: TestClient) -> None:
    payload = {
        "lines": [
            {
                "claim_id": "CLM-100",
                "line_num": 1,
                "beneficiary_id": "B1",
                "provider_id": "P1",
                "claim_setting": "practitioner",
                "dos": 20261015,
                "hcpcs_code": "99213",
                "modifiers": [],
                "units": 1,
            },
            {
                "claim_id": "CLM-100",
                "line_num": 2,
                "beneficiary_id": "B1",
                "provider_id": "P1",
                "claim_setting": "practitioner",
                "dos": 20261015,
                "hcpcs_code": "93000",
                "modifiers": ["59"],
                "units": 1,
            },
        ]
    }
    r_eval = client.post("/api/claims/evaluate", json=payload)
    assert r_eval.status_code == 200
    eval_data = r_eval.json()
    assert eval_data["lines_evaluated"] == 2
    assert len(eval_data["fired_edits"]) == 1
    assert eval_data["fired_edits"][0]["hcpcs_code"] == "93000"

    r_inv = client.post(
        "/api/investigate",
        json={
            "lines": payload["lines"],
            "fired_edits": eval_data["fired_edits"],
            "payer": "medicare",
            "quarter": "2026Q4",
        },
    )
    assert r_inv.status_code == 200
    inv = r_inv.json()
    assert inv["verdict"] == "DENY"
    assert "citations" in inv
    assert len(inv["citations"]) >= 1
    assert inv["backend"] in ("gemini", "deterministic_fallback")


def test_rule_studio_lifecycle_endpoints(client: TestClient) -> None:
    # 1. Compile NL -> DSL (via ClaimsCopilotAgent offline fallback)
    r_comp = client.post(
        "/api/rules/compile",
        json={
            "text": "Cap CPT 97110 at 3 units per day MAI 1 for practitioner",
            "prefer_gemini": False,
        },
    )
    assert r_comp.status_code == 200
    comp = r_comp.json()
    assert comp["backend"] in ("gemini", "deterministic_fallback")
    raw_spec = comp.get("spec") or comp.get("dsl")
    assert raw_spec is not None
    assert raw_spec["rule_type"] == "MUE_LIMIT"
    assert raw_spec["col1_code"] == "97110"
    assert raw_spec["mue_value"] == 3

    # 2. Check conflicts against CMS snapshot
    rule_spec = {k: v for k, v in raw_spec.items() if k not in ("spec", "dsl")}
    r_conf = client.post("/api/rules/check-conflicts", json=rule_spec)
    assert r_conf.status_code == 200
    assert r_conf.json()["has_conflicts"] is True

    # 3. Create immutable v1
    rule_spec["rule_id"] = "API-TEST-001"
    rule_spec["status"] = "DRAFT"
    r_create = client.post("/api/rules", json=rule_spec)
    assert r_create.status_code == 200
    assert r_create.json()["rule_id"] == "API-TEST-001"
    assert r_create.json()["version"] == 1

    # 4. Publish
    r_pub = client.post("/api/rules/API-TEST-001/publish", json={"version": 1})
    assert r_pub.status_code == 200
    assert r_pub.json()["status"] == "published"
    assert r_pub.json()["rule"]["status"] == "ACTIVE"

    # 5. List active
    r_list = client.get("/api/rules")
    assert r_list.status_code == 200
    assert any(r["rule_id"] == "API-TEST-001" for r in r_list.json()["rules"])

    # 6. Create v2 update
    rule_v2 = dict(rule_spec)
    rule_v2["mue_value"] = 2
    rule_v2["status"] = "ACTIVE"
    r_upd = client.post("/api/rules", json=rule_v2)
    assert r_upd.status_code == 200
    v2 = r_upd.json()
    assert v2["version"] > 1

    # 7. History & Diff
    r_hist = client.get("/api/rules/API-TEST-001/history")
    assert r_hist.status_code == 200
    assert len(r_hist.json()["history"]) >= 2

    r_diff = client.get(f"/api/rules/API-TEST-001/diff?v1=1&v2={v2['version']}")
    assert r_diff.status_code == 200
    assert "mue_value" in str(r_diff.json())

    # 8. Rollback
    r_rb = client.post("/api/rules/API-TEST-001/rollback", json={"target_version": 1})
    assert r_rb.status_code == 200
    assert r_rb.json()["rule"]["mue_value"] == 3
    assert r_rb.json()["rule"]["version"] > v2["version"]

    # 9. Simulate impact of a NEW candidate rule on inline claim lines
    sim_rule = dict(rule_spec)
    sim_rule["rule_id"] = "API-SIM-001"
    sim_rule["mue_value"] = 2
    r_sim = client.post(
        "/api/rules/simulate",
        json={
            "rule": sim_rule,
            "claim_lines": [
                {
                    "claim_id": "SIM-1",
                    "line_num": 1,
                    "beneficiary_id": "B1",
                    "provider_id": "P1",
                    "claim_setting": "practitioner",
                    "dos": 20261015,
                    "hcpcs_code": "97110",
                    "modifiers": [],
                    "units": 4,
                }
            ],
        },
    )
    assert r_sim.status_code == 200
    assert r_sim.json()["lines_evaluated"] == 1
    assert r_sim.json()["newly_fired_count"] >= 1


def test_reload_invalid_quarter_rejected(client: TestClient) -> None:
    r = client.post("/api/reload/INVALID")
    assert r.status_code == 400
