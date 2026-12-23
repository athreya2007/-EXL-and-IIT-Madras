"""FastAPI Gateway for the ClaimsAI Real-Time Clinical Claim Auditing Engine.

Endpoints:
- Health, Status & Live Hot Reload:
  - ``GET /health``
  - ``GET /api/status``
  - ``GET /api/analytics``
  - ``POST /api/reload/{quarter}``
- Tier 1 Deterministic Audit Engine:
  - ``POST /api/stream/run``
  - ``POST /api/claims/evaluate``
- Tier 2 Single Gemini Copilot Agent & Policy RAG (strictly off the hot path):
  - ``POST /api/investigate``
  - ``GET /api/rag/status``
  - ``POST /api/rag/reindex``
  - ``POST /api/rag/search``
- Smart Rule Studio:
  - ``POST /api/rules/compile`` (Gemini JSON schema ``RuleDSL`` + deterministic fallback)
  - ``POST /api/rules/check-conflicts``
  - ``POST /api/rules/simulate``
  - ``POST /api/rules``, ``GET /api/rules``
  - ``GET /api/rules/{rule_id}/history``, ``GET /api/rules/{rule_id}/diff?v1=&v2=``
  - ``POST /api/rules/{rule_id}/publish``, ``POST /api/rules/{rule_id}/rollback``
- Static SPA serving of ``frontend/dist/`` when built.
"""

from __future__ import annotations

import logging
import os
import re
import time

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ai_layer.copilot_agent import ClaimsCopilotAgent
from ai_layer.policy_rag import get_default_rag_store
from contracts.schemas import (
    ACTIVE_QUARTER,
    DELETION_SENTINEL,
    STAGING_QUARTER,
    AuditReport,
    ClaimLine,
    CustomRuleSpec,
    FiredEdit,
    PolicyCitation,
    dos_to_quarter,
    normalize_code,
    normalize_modifier,
)
from engine.catalog import HotReloadManager
from engine.models import ReloadEvent
from engine.stream_runner import StreamEvaluator
from rules.conflict_detector import check_conflicts
from rules.dsl import RuleDSL, generate_rule_id, validate_rule_spec
from rules.repository import DEFAULT_DB_PATH, RuleRepository
from rules.simulator import simulate_rule_impact

logger = logging.getLogger(__name__)

NCCI_DIR = Path(os.getenv("NCCI_DATA_DIR", "data/processed/ncci"))
CLAIMS_PATH = Path(os.getenv("CLAIMS_DATA_PATH", "data/processed/claims/claims_1000k.parquet"))
CLAIMS_DIR_FALLBACK = Path("data/processed/claims")
RULES_DB_PATH = Path(os.getenv("RULES_DB_PATH", str(DEFAULT_DB_PATH)))
FRONTEND_DIST = Path("frontend/dist")

# Singletons initialized cleanly (heavy CMS tables loaded safely in lifespan)
manager = HotReloadManager(data_dir=NCCI_DIR, auto_load=False)
evaluator = StreamEvaluator(manager)
repository = RuleRepository(db_path=RULES_DB_PATH)
rag_store = get_default_rag_store()
copilot = ClaimsCopilotAgent(rag_store=rag_store)
_last_stream_telemetry: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------

def _resolve_claims_path() -> Path:
    if CLAIMS_PATH.exists():
        return CLAIMS_PATH
    if CLAIMS_DIR_FALLBACK.exists():
        return CLAIMS_DIR_FALLBACK
    return CLAIMS_PATH


def _reload_event_to_dict(ev: ReloadEvent | dict[str, Any]) -> dict[str, Any]:
    data = asdict(ev) if is_dataclass(ev) else dict(ev)
    elapsed_ms = float(data.get("elapsed_ms", 0.0) or 0.0)
    data.setdefault("elapsed_s", round(elapsed_ms / 1000.0, 4))
    return data


def _fired_edit_to_dict(edit: FiredEdit | dict[str, Any]) -> dict[str, Any]:
    if hasattr(edit, "_asdict"):
        d = edit._asdict()
    elif is_dataclass(edit):
        d = asdict(edit)
    else:
        d = dict(edit)
    if d.get("modifier_indicator") == -1:
        d["modifier_indicator"] = None
    if d.get("mue_limit") == -1:
        d["mue_limit"] = None
    if d.get("mai") == -1:
        d["mai"] = None
    return d


def _rule_spec_to_dict(spec: CustomRuleSpec | dict[str, Any]) -> dict[str, Any]:
    if isinstance(spec, dict):
        d = dict(spec)
        if isinstance(d.get("spec"), dict):
            merged = dict(d["spec"])
            for k in ("change_note", "created_at", "rolled_back_from_version", "is_active", "version", "status", "rule_id"):
                if k in d and d[k] is not None:
                    merged[k] = d[k]
            d = merged
        status = str(d.get("status") or "DRAFT").upper()
        if isinstance(d.get("required_modifiers"), tuple):
            d["required_modifiers"] = list(d["required_modifiers"])
        d.setdefault("active", status == "ACTIVE")
        d.setdefault("is_active", d["active"])
        d["spec"] = dict(d)
        d["dsl"] = dict(d)
        return d

    d = asdict(spec)
    d["required_modifiers"] = list(spec.required_modifiers)
    d["active"] = spec.status.upper() == "ACTIVE"
    d["is_active"] = d["active"]
    d["spec"] = dict(d)
    d["dsl"] = dict(d)
    return d


def _citation_to_dict(citation: PolicyCitation | dict[str, Any]) -> dict[str, Any]:
    return asdict(citation) if is_dataclass(citation) else dict(citation)


def _audit_report_to_dict(report: AuditReport | dict[str, Any]) -> dict[str, Any]:
    if is_dataclass(report):
        d = asdict(report)
    else:
        d = dict(report)
    d["deterministic_edits"] = [_fired_edit_to_dict(e) for e in (report.deterministic_edits if isinstance(report, AuditReport) else d.get("deterministic_edits", []))]
    d["citations"] = [_citation_to_dict(c) for c in (report.citations if isinstance(report, AuditReport) else d.get("citations", []))]
    d["recommended_actions"] = list(d.get("recommended_actions") or [])
    d["tool_calls_used"] = list(d.get("tool_calls_used") or [])
    # Convenience aliases for UI compatibility
    d.setdefault("explanation", d.get("summary", ""))
    d.setdefault("recommendations", d["recommended_actions"])
    return d


def _coerce_dos_int(raw: Any) -> int:
    if isinstance(raw, int):
        return raw
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) >= 8:
        return int(digits[:8])
    raise HTTPException(status_code=422, detail=f"Invalid DOS value: {raw!r}. Expected YYYYMMDD.")


def _coerce_modifiers(raw: Any) -> tuple[str, ...]:
    if not raw:
        return ()
    if isinstance(raw, str):
        parts = [p for p in re.split(r"[,;\s|]+", raw) if p.strip()]
    else:
        parts = [str(p) for p in raw if str(p).strip()]
    out: list[str] = []
    for p in parts:
        m = normalize_modifier(p)
        if m:
            out.append(m)
    return tuple(out)


def _extract_rule_payload(body: dict[str, Any]) -> dict[str, Any]:
    for key in ("rule", "spec", "dsl"):
        nested = body.get(key)
        if isinstance(nested, dict):
            return dict(nested)
    return dict(body)


def _coerce_rule_spec(raw: dict[str, Any], *, assign_id: bool = True) -> CustomRuleSpec:
    data = dict(raw)
    rule_type = str(data.get("rule_type") or "PTP_PAIR").strip().upper()
    if assign_id and not str(data.get("rule_id") or "").strip():
        data["rule_id"] = generate_rule_id(rule_type)
    if not data.get("setting") and data.get("claim_setting"):
        data["setting"] = data["claim_setting"]
    if not data.get("col1_code") and data.get("hcpcs_code") and rule_type in ("MUE_LIMIT", "MODIFIER_REQUIRED", "CODE_EXCLUSION"):
        data["col1_code"] = data["hcpcs_code"]
    if data.get("deletion_date") in (None, "", "*"):
        data["deletion_date"] = DELETION_SENTINEL
    if data.get("effective_date") in (None, ""):
        data["effective_date"] = 20261001
    if not data.get("name"):
        data["name"] = f"{rule_type} {data.get('col1_code') or data.get('rule_id') or 'Rule'}".strip()
    if data.get("source_text") is None and data.get("natural_language"):
        data["source_text"] = data["natural_language"]
    if "required_modifiers" in data and isinstance(data["required_modifiers"], str):
        data["required_modifiers"] = list(_coerce_modifiers(data["required_modifiers"]))
    try:
        return RuleDSL.from_dict(data).to_spec()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid rule specification: {exc}") from exc


def _parse_claim_lines(raw_lines: list[dict[str, Any]]) -> list[ClaimLine]:
    parsed: list[ClaimLine] = []
    for idx, item in enumerate(raw_lines, start=1):
        claim_id = str(item.get("claim_id") or f"CLM-{idx}")
        line_num = int(item.get("line_num") or item.get("line_number") or idx)
        beneficiary_id = str(item.get("beneficiary_id") or "BENE-DEFAULT")
        provider_id = str(item.get("provider_id") or "PRV-DEFAULT")
        setting = str(item.get("claim_setting") or item.get("setting") or "practitioner").strip().lower()
        dos = _coerce_dos_int(item.get("dos"))
        code = normalize_code(str(item.get("hcpcs_code") or ""))
        if not code:
            raise HTTPException(status_code=422, detail=f"Line {idx} is missing hcpcs_code.")
        mods = _coerce_modifiers(item.get("modifiers"))
        units = int(item.get("units", 1))
        parsed.append(
            ClaimLine(
                claim_id=claim_id,
                line_num=line_num,
                beneficiary_id=beneficiary_id,
                provider_id=provider_id,
                claim_setting=setting,
                dos=dos,
                hcpcs_code=code,
                modifiers=mods,
                units=units,
            )
        )
    return parsed


def _parse_fired_edit_dict(item: dict[str, Any]) -> FiredEdit:
    raw_ccmi = item.get("modifier_indicator")
    ccmi = -1 if raw_ccmi in (None, "") else int(raw_ccmi)
    raw_mue = item.get("mue_limit") if item.get("mue_limit") is not None else item.get("mue_value")
    mue_limit = -1 if raw_mue in (None, "") else int(raw_mue)
    raw_mai = item.get("mai")
    mai = -1 if raw_mai in (None, "") else int(raw_mai)
    raw_dos = item.get("dos") or 20261015
    dos = int(re.sub(r"\D", "", str(raw_dos))[:8]) if not isinstance(raw_dos, int) else raw_dos
    return FiredEdit(
        claim_id=str(item.get("claim_id") or "CLM-1"),
        line_num=int(item.get("line_num") or 1),
        beneficiary_id=str(item.get("beneficiary_id") or "BENE-DEFAULT"),
        provider_id=str(item.get("provider_id") or "PRV-DEFAULT"),
        claim_setting=str(item.get("claim_setting") or item.get("setting") or "practitioner").strip().lower(),
        dos=dos,
        quarter=str(item.get("quarter") or dos_to_quarter(dos)),
        hcpcs_code=normalize_code(str(item.get("hcpcs_code") or "")),
        edit_type=str(item.get("edit_type") or "PTP").upper(),
        rule_id=str(item.get("rule_id") or "UNKNOWN"),
        cms_table_version=str(item.get("cms_table_version") or "unknown"),
        action=str(item.get("action") or "DENY"),
        severity=str(item.get("severity") or "HIGH"),
        explanation=str(item.get("explanation") or ""),
        paired_code=normalize_code(str(item.get("paired_code") or "")),
        modifier_indicator=ccmi,
        mue_limit=mue_limit,
        mai=mai,
        submitted_units=int(item.get("submitted_units") or item.get("total_units") or 0),
    )


def _get_active_rules_for_engine() -> list[CustomRuleSpec]:
    try:
        return [r for r in repository.list_active() if isinstance(r, CustomRuleSpec)]
    except Exception as exc:
        logger.warning("Failed to list active custom rules from repository: %s", exc)
        return []


def _status_payload() -> dict[str, Any]:
    raw_status = manager.get_status()
    snap = manager.snapshot
    loaded = list(snap.loaded_quarters)
    available = manager.discover_available_quarters()
    staged = [q for q in available if q not in loaded]
    if not available and STAGING_QUARTER not in loaded:
        staged = [STAGING_QUARTER]
    active_rules = _get_active_rules_for_engine()
    history = [_reload_event_to_dict(ev) for ev in manager.reload_history]
    return {
        **raw_status,
        "status": "ok",
        "loaded_quarters": loaded,
        "active_quarters": loaded,
        "staged_quarters": staged,
        "available_quarters": available,
        "snapshot_version": snap.version,
        "active_rule_count": len(active_rules),
        "custom_rule_count": len(snap.custom_rules),
        "total_ptp_rows": snap.total_ptp_rows(),
        "total_mue_rows": snap.total_mue_rows(),
        "is_reloading": manager.is_reloading,
        "reload_history": history,
        "reload_events": history,
        "telemetry": dict(_last_stream_telemetry),
    }


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class StreamRunRequest(BaseModel):
    limit: int | None = Field(default=None, ge=1)
    max_lines: int | None = Field(default=None, ge=1)
    sample_size: int | None = Field(default=None, ge=1)
    batch_size: int = Field(default=50_000, ge=100, le=250_000)
    reload_trigger_at: int | None = Field(default=None, ge=1)
    reload_quarter: str | None = None
    collect_edits_limit: int = Field(default=100, ge=1, le=1000)


class EvaluateClaimsRequest(BaseModel):
    lines: list[dict[str, Any]] = Field(default_factory=list)


class InvestigateRequest(BaseModel):
    edit: dict[str, Any] | None = None
    fired_edit: dict[str, Any] | None = None
    edits: list[dict[str, Any]] | None = None
    encounter_lines: list[dict[str, Any]] | None = None
    lines: list[dict[str, Any]] | None = None
    payer: str = "medicare"
    quarter: str | None = None
    cms_quarter: str | None = None
    top_k: int = Field(default=4, ge=1, le=12)


class RagSearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=4, ge=1, le=20)
    claim_setting: str | None = None
    payer: str | None = None
    effective_quarter: str | None = None


class CompileRuleRequest(BaseModel):
    text: str | None = None
    prompt: str | None = None
    natural_language: str | None = None
    prefer_gemini: bool = True
    rule_id: str = ""
    setting: str | None = None
    effective_date: int | None = None
    deletion_date: int | None = None


class SimulateRuleRequest(BaseModel):
    rule: dict[str, Any] | None = None
    spec: dict[str, Any] | None = None
    dsl: dict[str, Any] | None = None
    sample_size: int | None = Field(default=None, ge=1, le=500_000)
    limit: int | None = Field(default=None, ge=1, le=500_000)
    max_lines: int = Field(default=50_000, ge=1, le=500_000)
    claim_lines: list[dict[str, Any]] | None = None


# ---------------------------------------------------------------------------
# Lifespan & App initialization
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Safely load 2026Q4 active (2027Q1 stays staged) + active custom rules."""
    active_rules = _get_active_rules_for_engine()
    if NCCI_DIR.exists():
        try:
            manager.load_initial(quarters=(ACTIVE_QUARTER,), custom_rules=active_rules)
            logger.info(
                "Loaded initial snapshot v%s with quarters=%s and %d active custom rules",
                manager.snapshot.version,
                manager.snapshot.loaded_quarters,
                len(active_rules),
            )
        except Exception as exc:
            logger.warning("Initial catalog load skipped/failed: %s", exc)
    else:
        logger.warning("NCCI directory %s not found; starting with empty catalog.", NCCI_DIR)
        if active_rules:
            manager.swap_custom_rules(active_rules)
    yield


app = FastAPI(
    title="ClaimsAI — Real-Time Clinical Claim Auditing Engine",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Health, Status, Analytics & Hot Reload
# ---------------------------------------------------------------------------

@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "snapshot_version": manager.snapshot.version,
        "loaded_quarters": list(manager.snapshot.loaded_quarters),
    }


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    return _status_payload()


@app.get("/api/analytics")
def get_analytics() -> dict[str, Any]:
    snap = manager.snapshot
    active_rules = _get_active_rules_for_engine()
    try:
        all_rules = repository.list_all()
    except Exception:
        all_rules = active_rules
    rule_type_counts = dict(Counter(str(r.rule_type) for r in active_rules))
    rag_status = rag_store.get_status()
    history = [_reload_event_to_dict(ev) for ev in manager.reload_history]

    return {
        "status": "ok",
        "snapshot_version": snap.version,
        "loaded_quarters": list(snap.loaded_quarters),
        "total_ptp_rows": snap.total_ptp_rows(),
        "total_mue_rows": snap.total_mue_rows(),
        "quarter_routing": _last_stream_telemetry.get("quarter_routing", {}),
        "edit_type_breakdown": _last_stream_telemetry.get("edit_type_breakdown", {}),
        "last_stream_telemetry": dict(_last_stream_telemetry),
        "recent_reloads": history[-10:],
        "reload_count": len(history),
        "rule_counts": {
            "active": len(active_rules),
            "total": len(all_rules),
            "by_type": rule_type_counts,
        },
        "rag_status": rag_status,
    }


@app.post("/api/reload/{quarter}")
def trigger_hot_reload(quarter: str) -> dict[str, Any]:
    q = quarter.strip().upper()
    if not re.match(r"^\d{4}Q[1-4]$", q):
        raise HTTPException(status_code=400, detail=f"Invalid quarter format: {quarter!r}. Expected YYYYQ# (e.g., 2027Q1).")

    available = manager.discover_available_quarters()
    if available and q not in available:
        raise HTTPException(
            status_code=404,
            detail=f"Quarter {q} not found in {NCCI_DIR}. Available: {available}",
        )

    before_version = manager.snapshot.version
    thread = manager.reload_quarter_async(q)
    thread.join(timeout=0.05)
    is_still_running = thread.is_alive()

    latest_event = None
    if not is_still_running and manager.reload_history:
        latest_event = _reload_event_to_dict(manager.reload_history[-1])

    return {
        "status": "reloading" if is_still_running else "completed",
        "quarter": q,
        "snapshot_version_before": before_version,
        "snapshot_version": manager.snapshot.version,
        "loaded_quarters": list(manager.snapshot.loaded_quarters),
        "is_reloading": is_still_running or manager.is_reloading,
        "event": latest_event,
    }


# ---------------------------------------------------------------------------
# Tier 1 Stream Audit & Synchronous Claim Evaluation
# ---------------------------------------------------------------------------

@app.post("/api/stream/run")
def run_stream_audit(req: StreamRunRequest) -> dict[str, Any]:
    global _last_stream_telemetry

    limit = req.limit or req.max_lines or req.sample_size or 50_000
    claims_path = _resolve_claims_path()
    if not claims_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Claims Parquet path not found: {claims_path}. Run scripts/prepare_data.py first.",
        )

    snap_before = manager.snapshot.version
    metrics, sample_edits, quarter_routing_raw = evaluator.run_parquet_stream(
        claims_path=claims_path,
        limit=limit,
        batch_size=req.batch_size,
        reload_trigger_at=req.reload_trigger_at,
        reload_quarter=req.reload_quarter,
        collect_edits_limit=req.collect_edits_limit,
    )
    snap_after = manager.snapshot.version

    m_dict = metrics.to_dict() if hasattr(metrics, "to_dict") else dict(metrics)
    quarter_counts: dict[str, int] = {}
    if isinstance(quarter_routing_raw, dict):
        quarter_counts = {str(k): int(v) for k, v in quarter_routing_raw.items()}
    elif isinstance(quarter_routing_raw, list):
        for item in quarter_routing_raw:
            if isinstance(item, dict):
                q = str(item.get("quarter") or "unknown")
                quarter_counts[q] = quarter_counts.get(q, 0) + int(item.get("count", item.get("lines", 1)))
    if not quarter_counts and isinstance(m_dict.get("quarter_counts"), dict):
        quarter_counts = {str(k): int(v) for k, v in m_dict["quarter_counts"].items()}

    edit_dicts = [_fired_edit_to_dict(e) for e in sample_edits]
    edit_type_breakdown = dict(Counter(str(e.get("edit_type") or "UNKNOWN") for e in edit_dicts))
    if isinstance(m_dict.get("edit_type_counts"), dict) and m_dict["edit_type_counts"]:
        edit_type_breakdown = {str(k): int(v) for k, v in m_dict["edit_type_counts"].items()}

    lines_processed = int(m_dict.get("lines_processed") or m_dict.get("total_lines") or limit)
    elapsed_s = float(m_dict.get("elapsed_s") or 0.0)
    throughput = float(m_dict.get("lines_per_sec") or m_dict.get("throughput_lps") or 0.0)
    fired_count = int(m_dict.get("fired_edits") or m_dict.get("edits_fired") or len(edit_dicts))
    dropped = int(m_dict.get("dropped_lines") or 0)

    payload = {
        **m_dict,
        "lines_processed": lines_processed,
        "total_lines": lines_processed,
        "elapsed_s": round(elapsed_s, 4),
        "throughput_lps": round(throughput, 1),
        "lines_per_sec": round(throughput, 1),
        "fired_edits": fired_count,
        "fired_edits_count": fired_count,
        "dropped_lines": dropped,
        "quarter_routing": quarter_counts,
        "quarter_breakdown": quarter_counts,
        "edit_type_breakdown": edit_type_breakdown,
        "reload_events": [_reload_event_to_dict(ev) for ev in manager.reload_history],
        "sample_edits": edit_dicts,
        "snapshot_version_start": snap_before,
        "snapshot_version_end": snap_after,
    }
    _last_stream_telemetry = {
        "lines_processed": lines_processed,
        "elapsed_s": payload["elapsed_s"],
        "lines_per_sec": payload["lines_per_sec"],
        "fired_edits": fired_count,
        "dropped_lines": dropped,
        "quarter_routing": quarter_counts,
        "edit_type_breakdown": edit_type_breakdown,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    return payload


@app.post("/api/claims/evaluate")
def evaluate_claims(req: EvaluateClaimsRequest) -> dict[str, Any]:
    if not req.lines:
        return {
            "fired_edits": [],
            "lines_evaluated": 0,
            "elapsed_ms": 0.0,
            "snapshot_version": manager.snapshot.version,
            "quarters_used": [],
        }

    claim_lines = _parse_claim_lines(req.lines)
    t0 = time.perf_counter()
    snap = manager.snapshot
    edits = evaluator.evaluate_batch(claim_lines, snapshot=snap)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    quarters_used = sorted({dos_to_quarter(cl.dos) for cl in claim_lines})

    return {
        "fired_edits": [_fired_edit_to_dict(e) for e in edits],
        "lines_evaluated": len(claim_lines),
        "elapsed_ms": round(elapsed_ms, 3),
        "snapshot_version": snap.version,
        "quarters_used": quarters_used,
    }


# ---------------------------------------------------------------------------
# Tier 2 Single Gemini Copilot Agent & Policy RAG
# ---------------------------------------------------------------------------

@app.post("/api/investigate")
def investigate(req: InvestigateRequest) -> dict[str, Any]:
    raw_lines = req.encounter_lines or req.lines or []
    claim_lines = _parse_claim_lines(raw_lines) if raw_lines else []

    raw_edits: list[dict[str, Any]] = []
    if req.edits:
        raw_edits.extend(req.edits)
    elif req.edit or req.fired_edit:
        raw_edits.append(req.edit or req.fired_edit or {})

    parsed_edits: list[FiredEdit] = [_parse_fired_edit_dict(e) for e in raw_edits]

    # If lines were passed without precomputed edits, evaluate synchronously first
    snap = manager.snapshot
    if claim_lines and not parsed_edits and not (req.edit or req.fired_edit):
        parsed_edits = evaluator.evaluate_batch(claim_lines, snapshot=snap)

    quarter = req.quarter or req.cms_quarter
    if not quarter and claim_lines:
        quarter = dos_to_quarter(claim_lines[0].dos)
    elif not quarter and parsed_edits:
        quarter = parsed_edits[0].quarter

    report = copilot.investigate_claim(
        claim_lines,
        parsed_edits,
        payer=req.payer,
        quarter=quarter,
        snapshot=snap,
        top_k=req.top_k,
    )
    return _audit_report_to_dict(report)


@app.get("/api/rag/status")
def get_rag_status() -> dict[str, Any]:
    return rag_store.get_status()


@app.post("/api/rag/reindex")
def reindex_rag(force_recreate: bool = Query(default=False)) -> dict[str, Any]:
    result = rag_store.index_policies(force_recreate=force_recreate)
    status = rag_store.get_status()
    return {**status, **result}


@app.post("/api/rag/search")
def search_rag(req: RagSearchRequest) -> dict[str, Any]:
    query = req.query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Search query must not be empty.")
    citations = rag_store.search(
        query,
        top_k=req.top_k,
        claim_setting=req.claim_setting or None,
        payer=req.payer or None,
        effective_quarter=req.effective_quarter or None,
    )
    status = rag_store.get_status()
    return {
        "query": query,
        "backend": status.get("backend"),
        "count": len(citations),
        "citations": [_citation_to_dict(c) for c in citations],
    }


# ---------------------------------------------------------------------------
# Smart Rule Studio Endpoints
# ---------------------------------------------------------------------------

@app.post("/api/rules/compile")
def compile_rule(req: CompileRuleRequest) -> dict[str, Any]:
    text = (req.text or req.prompt or req.natural_language or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Natural language rule text is required.")

    result = copilot.compile_nl_rule(
        text,
        rule_id=req.rule_id,
        setting=req.setting,
        effective_date=req.effective_date if req.effective_date is not None else 20261001,
        deletion_date=req.deletion_date if req.deletion_date is not None else DELETION_SENTINEL,
        prefer_gemini=req.prefer_gemini,
    )
    spec_dict = _rule_spec_to_dict(result.spec) if result.spec else result.dsl.model_dump()
    return {
        "backend": result.backend,
        "compiler_backend": result.backend,
        "model": result.model,
        "dsl": spec_dict,
        "rule": spec_dict,
        "is_valid": result.is_valid,
        "errors": list(result.errors),
        "warnings": list(result.warnings),
    }


@app.post("/api/rules/check-conflicts")
def check_rule_conflicts(body: dict[str, Any]) -> dict[str, Any]:
    spec = _coerce_rule_spec(_extract_rule_payload(body))
    active_rules = _get_active_rules_for_engine()
    report = check_conflicts(spec, active_rules=active_rules, catalog_snapshot=manager.snapshot)
    d = asdict(report)
    conflicts = d.get("conflicts", [])
    duplicates = [c for c in conflicts if str(c.get("conflict_type", "")).upper() == "DUPLICATE"]
    warnings = [c for c in conflicts if str(c.get("severity", "")).lower() in ("warning", "info")]
    return {
        **d,
        "duplicates": duplicates,
        "warnings": warnings,
        "checked_against": {
            "active_custom_rules": len(active_rules),
            "loaded_quarters": list(manager.snapshot.loaded_quarters),
            "snapshot_version": manager.snapshot.version,
        },
    }


@app.post("/api/rules/simulate")
def simulate_rule(req: SimulateRuleRequest) -> dict[str, Any]:
    raw_rule = req.rule or req.spec or req.dsl
    if not isinstance(raw_rule, dict):
        raise HTTPException(status_code=422, detail="Missing 'rule' object in simulation request.")
    spec = _coerce_rule_spec(raw_rule)
    active_rules = _get_active_rules_for_engine()
    max_lines = req.sample_size or req.limit or req.max_lines

    claim_lines = _parse_claim_lines(req.claim_lines) if req.claim_lines else None
    claims_path = _resolve_claims_path()
    parquet_path = None if claim_lines else (claims_path if claims_path.exists() else None)

    report = simulate_rule_impact(
        spec,
        claim_lines=claim_lines,
        parquet_path=parquet_path,
        max_lines=max_lines,
        active_rules=active_rules,
    )
    d = asdict(report)
    return {
        **d,
        "sample_size": d["lines_evaluated"],
        "before_count": d["before_edit_count"],
        "after_count": d["after_edit_count"],
        "before_edits": d["before_edit_count"],
        "after_edits": d["after_edit_count"],
        "delta": d["delta_count"],
        "sample_new_edits": d.get("samples_newly_fired", []),
        "sample_suppressed_edits": d.get("samples_suppressed", []),
    }


@app.post("/api/rules")
def create_rule(body: dict[str, Any]) -> dict[str, Any]:
    spec = _coerce_rule_spec(_extract_rule_payload(body))
    validation_errors = validate_rule_spec(spec)
    if validation_errors:
        raise HTTPException(status_code=422, detail="; ".join(validation_errors))

    change_note = str(body.get("change_note") or "Created via API")
    status = body.get("status")
    existing = repository.get_latest(spec.rule_id)
    if existing is not None:
        created = repository.update(spec.rule_id, spec, status=status, change_note=change_note)
    else:
        created = repository.create(spec, status=status, change_note=change_note)

    if created.status.upper() == "ACTIVE":
        manager.swap_custom_rules(_get_active_rules_for_engine())

    return _rule_spec_to_dict(created)


@app.get("/api/rules")
def list_rules(include_all: bool = Query(default=False)) -> dict[str, Any]:
    rules = repository.list_all() if include_all else repository.list_active()
    serialized = [_rule_spec_to_dict(r) for r in rules]
    return {"rules": serialized, "count": len(serialized)}


@app.get("/api/rules/{rule_id}/history")
def get_rule_history(rule_id: str) -> dict[str, Any]:
    history = repository.get_history(rule_id)
    if not history:
        raise HTTPException(status_code=404, detail=f"Rule {rule_id!r} not found.")
    serialized = [_rule_spec_to_dict(r) for r in history]
    return {"rule_id": rule_id, "history": serialized, "count": len(serialized)}


@app.get("/api/rules/{rule_id}/diff")
def diff_rule(rule_id: str, v1: int = Query(...), v2: int = Query(...)) -> dict[str, Any]:
    try:
        diff = repository.diff_versions(rule_id, v1, v2)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if isinstance(diff, dict):
        changes = diff.get("changes")
        if changes is None and isinstance(diff.get("fields"), dict):
            changes = [
                {"field": k, "before": v.get("v1"), "after": v.get("v2")}
                for k, v in diff["fields"].items()
            ]
        return {
            **diff,
            "rule_id": rule_id,
            "v1": v1,
            "v2": v2,
            "changes": changes or [],
        }
    return {"rule_id": rule_id, "v1": v1, "v2": v2, "diff": diff, "changes": []}


@app.post("/api/rules/{rule_id}/publish")
def publish_rule(rule_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = body or {}
    version = payload.get("version")
    change_note = str(payload.get("change_note") or "Published to live engine")
    try:
        published = repository.publish(
            rule_id,
            version=int(version) if version is not None else None,
            change_note=change_note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ev = manager.swap_custom_rules(_get_active_rules_for_engine())
    return {
        "status": "published",
        "rule": _rule_spec_to_dict(published),
        "snapshot_version": manager.snapshot.version,
        "reload_event": _reload_event_to_dict(ev),
    }


@app.post("/api/rules/{rule_id}/rollback")
def rollback_rule(rule_id: str, body: dict[str, Any]) -> dict[str, Any]:
    target = body.get("target_version") if body.get("target_version") is not None else body.get("version")
    if target is None:
        raise HTTPException(status_code=422, detail="target_version (or version) is required.")
    change_note = body.get("change_note")
    try:
        rolled = repository.rollback(
            rule_id,
            int(target),
            activate=True,
            change_note=change_note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ev = manager.swap_custom_rules(_get_active_rules_for_engine())
    return {
        "status": "rolled_back",
        "rule": _rule_spec_to_dict(rolled),
        "snapshot_version": manager.snapshot.version,
        "reload_event": _reload_event_to_dict(ev),
    }


# ---------------------------------------------------------------------------
# Built frontend static serving (when frontend/dist exists)
# ---------------------------------------------------------------------------

if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path == "health":
            raise HTTPException(status_code=404, detail="Not found")
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
