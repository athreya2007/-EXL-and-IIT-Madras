"""Immutable versioned NCCI catalog snapshots and lock-free hot-reload manager.

Readers ALWAYS grab a single immutable reference (`snap = manager.snapshot`)
with zero locks. Background reload threads parse and index new CMS quarters via
Polars (releasing the GIL), build a brand-new immutable CatalogSnapshot retaining
all previously loaded quarters + the newly loaded quarter + active custom rules,
and publish it via a single atomic reference swap:

    self._snapshot = new_snapshot
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from contracts.schemas import (
    ACTIVE_QUARTER,
    DELETION_SENTINEL,
    QUARTER_TO_VERSION,
    CustomRuleSpec,
    dos_to_quarter,
    normalize_code,
)
from engine.custom_evaluator import EMPTY_CUSTOM_RULES, CompiledCustomRules, compile_custom_rules
from engine.models import MUEEntry, PTPEntry, ReloadEvent, parse_mai

logger = logging.getLogger(__name__)

_QUARTER_RE = re.compile(r"(\d{4}Q[1-4])")
_SETTING_RE = re.compile(r"setting=([a-zA-Z0-9_-]+)")


@dataclass(frozen=True, slots=True)
class QuarterTables:
    """Immutable indexed PTP and MUE lookup tables for one CMS quarter."""

    quarter: str
    version: str
    ptp: dict[str, dict[tuple[str, str], tuple[PTPEntry, ...]]] = field(default_factory=dict)
    mue: dict[str, dict[str, MUEEntry]] = field(default_factory=dict)
    ptp_row_count: int = 0
    mue_row_count: int = 0

    def get_ptp_table(self, setting: str) -> dict[tuple[str, str], tuple[PTPEntry, ...]] | None:
        return self.ptp.get(setting)

    def get_mue_table(self, setting: str) -> dict[str, MUEEntry] | None:
        return self.mue.get(setting)

    def lookup_ptp(self, setting: str, col1: str, col2: str) -> tuple[PTPEntry, ...]:
        table = self.ptp.get(setting)
        if not table:
            return ()
        return table.get((col1, col2), ())

    def lookup_mue(self, setting: str, code: str) -> MUEEntry | None:
        table = self.mue.get(setting)
        if not table:
            return None
        return table.get(code)


@dataclass(frozen=True, slots=True)
class CatalogSnapshot:
    """Immutable point-in-time snapshot of all loaded quarters + custom rules."""

    version: int
    created_at: float
    quarters: dict[str, QuarterTables]
    custom_rules: tuple[CustomRuleSpec, ...] = ()
    compiled_custom: CompiledCustomRules = EMPTY_CUSTOM_RULES

    @property
    def loaded_quarters(self) -> tuple[str, ...]:
        return tuple(sorted(self.quarters.keys()))

    def get_quarter(self, quarter: str) -> QuarterTables | None:
        return self.quarters.get(quarter)

    def get_quarter_for_dos(self, dos: int) -> QuarterTables | None:
        """Strict DOS-to-quarter lookup. Returns None if target quarter is not loaded."""
        return self.quarters.get(dos_to_quarter(dos))

    def total_ptp_rows(self) -> int:
        return sum(q.ptp_row_count for q in self.quarters.values())

    def total_mue_rows(self) -> int:
        return sum(q.mue_row_count for q in self.quarters.values())


def _pick_column(columns: Sequence[str], candidates: tuple[str, ...]) -> str | None:
    col_map = {c.lower(): c for c in columns}
    for cand in candidates:
        found = col_map.get(cand.lower())
        if found is not None:
            return found
    return None


def _extract_quarter_from_path(path: Path) -> str | None:
    m = _QUARTER_RE.search(str(path))
    return m.group(1) if m else None


def _extract_setting_from_path(path: Path) -> str | None:
    m = _SETTING_RE.search(str(path))
    if m:
        return m.group(1).lower()
    stem = path.stem.lower()
    for s in ("practitioner", "hospital", "dme"):
        if s in stem:
            return s
    return None


def _find_parquet_files(base_dir: Path, quarter: str) -> list[Path]:
    """Locate Parquet files for a given quarter under a partitioned or flat directory."""
    if not base_dir.exists():
        return []
    matches: list[Path] = []
    for path in sorted(base_dir.rglob("*.parquet")):
        q = _extract_quarter_from_path(path)
        if q == quarter:
            matches.append(path)
    if matches:
        return matches
    return sorted(base_dir.glob("*.parquet"))


def _load_ptp_for_quarter(
    ptp_dir: Path, quarter: str
) -> tuple[dict[str, dict[tuple[str, str], tuple[PTPEntry, ...]]], int, str]:
    """Load and index PTP Parquet files for one quarter via Polars."""
    files = _find_parquet_files(ptp_dir, quarter)
    if not files:
        return {}, 0, QUARTER_TO_VERSION.get(quarter, f"unknown-{quarter}")

    raw_index: dict[str, dict[tuple[str, str], tuple[PTPEntry, ...]]] = {}
    total_rows = 0
    detected_version = QUARTER_TO_VERSION.get(quarter, f"unknown-{quarter}")

    for path in files:
        df = pl.read_parquet(path)
        if df.is_empty():
            continue
        cols = df.columns

        q_col = _pick_column(cols, ("quarter", "cms_quarter"))
        if q_col is not None:
            df = df.filter(pl.col(q_col) == quarter)
            if df.is_empty():
                continue

        v_col = _pick_column(cols, ("cms_table_version", "version", "table_version"))
        if v_col is not None:
            first_v = df[v_col][0]
            if first_v:
                detected_version = str(first_v)

        c1_col = _pick_column(cols, ("col1_code", "column_1", "col1", "column1"))
        c2_col = _pick_column(cols, ("col2_code", "column_2", "col2", "column2"))
        eff_col = _pick_column(cols, ("effective_date", "eff_date"))
        del_col = _pick_column(cols, ("deletion_date", "del_date"))
        mi_col = _pick_column(cols, ("modifier_indicator", "ccmi", "mod_ind"))
        s_col = _pick_column(cols, ("claim_setting", "setting"))

        if not (c1_col and c2_col and eff_col and mi_col):
            logger.warning("Skipping PTP parquet %s: missing required columns %s", path, cols)
            continue

        exprs: list[pl.Expr] = [
            pl.col(c1_col).cast(pl.String).str.strip_chars().str.to_uppercase().str.zfill(5).alias("_c1"),
            pl.col(c2_col).cast(pl.String).str.strip_chars().str.to_uppercase().str.zfill(5).alias("_c2"),
            pl.col(eff_col).cast(pl.Int32).alias("_eff"),
            pl.col(mi_col).cast(pl.Int32).alias("_mi"),
        ]
        if del_col is not None:
            exprs.append(
                pl.col(del_col).cast(pl.Int32).fill_null(DELETION_SENTINEL).alias("_del")
            )
        else:
            exprs.append(pl.lit(DELETION_SENTINEL, dtype=pl.Int32).alias("_del"))

        if s_col is not None:
            exprs.append(pl.col(s_col).cast(pl.String).str.strip_chars().str.to_lowercase().alias("_setting"))
        else:
            inferred_setting = _extract_setting_from_path(path) or "practitioner"
            exprs.append(pl.lit(inferred_setting).alias("_setting"))

        norm = df.select(exprs)
        total_rows += norm.height

        c1_list = norm["_c1"].to_list()
        c2_list = norm["_c2"].to_list()
        eff_list = norm["_eff"].to_list()
        del_list = norm["_del"].to_list()
        mi_list = norm["_mi"].to_list()
        set_list = norm["_setting"].to_list()

        # Store single-entry pairs directly as a 1-tuple to avoid intermediate list churn.
        if s_col is None or norm["_setting"].n_unique() == 1:
            setting = str(set_list[0])
            bucket = raw_index.setdefault(setting, {})
            b_get = bucket.get
            for c1, c2, eff, dele, mi in zip(c1_list, c2_list, eff_list, del_list, mi_list):
                pair = (c1, c2)
                entry = (eff, dele, mi)
                existing = b_get(pair)
                if existing is None:
                    bucket[pair] = (entry,)
                else:
                    bucket[pair] = existing + (entry,)
        else:
            for c1, c2, eff, dele, mi, setting in zip(
                c1_list, c2_list, eff_list, del_list, mi_list, set_list
            ):
                bucket = raw_index.setdefault(setting, {})
                pair = (c1, c2)
                entry = (eff, dele, mi)
                existing = bucket.get(pair)
                if existing is None:
                    bucket[pair] = (entry,)
                else:
                    bucket[pair] = existing + (entry,)

    return raw_index, total_rows, detected_version


def _load_mue_for_quarter(
    mue_dir: Path, quarter: str
) -> tuple[dict[str, dict[str, MUEEntry]], int]:
    """Load and index MUE Parquet files for one quarter via Polars."""
    files = _find_parquet_files(mue_dir, quarter)
    if not files:
        return {}, 0

    index: dict[str, dict[str, MUEEntry]] = {}
    total_rows = 0

    for path in files:
        df = pl.read_parquet(path)
        if df.is_empty():
            continue
        cols = df.columns

        q_col = _pick_column(cols, ("quarter", "cms_quarter"))
        if q_col is not None:
            df = df.filter(pl.col(q_col) == quarter)
            if df.is_empty():
                continue

        code_col = _pick_column(cols, ("hcpcs_code", "cpt_code", "code", "hcpcs"))
        val_col = _pick_column(cols, ("mue_value", "mue_limit", "max_units", "units_limit"))
        mai_col = _pick_column(cols, ("mai", "mue_adjudication_indicator", "adjudication_indicator"))
        s_col = _pick_column(cols, ("claim_setting", "setting"))

        if not (code_col and val_col):
            logger.warning("Skipping MUE parquet %s: missing required columns %s", path, cols)
            continue

        codes = (
            df[code_col]
            .cast(pl.String)
            .str.strip_chars()
            .str.to_uppercase()
            .str.zfill(5)
            .to_list()
        )
        vals = df[val_col].cast(pl.Int32).to_list()
        if mai_col is not None:
            raw_mais = df[mai_col].to_list()
            mais = [parse_mai(m) for m in raw_mais]
        else:
            mais = [1] * len(codes)

        if s_col is not None:
            settings = df[s_col].cast(pl.String).str.strip_chars().str.to_lowercase().to_list()
        else:
            inferred_setting = _extract_setting_from_path(path) or "practitioner"
            settings = [inferred_setting] * len(codes)

        total_rows += len(codes)
        for code, val, mai, setting in zip(codes, vals, mais, settings):
            if val is None:
                continue
            bucket = index.setdefault(setting, {})
            bucket[normalize_code(code)] = (int(val), int(mai))

    return index, total_rows


def load_quarter_tables(data_dir: Path, quarter: str) -> QuarterTables:
    """Load both PTP and MUE tables for a quarter from data_dir."""
    ptp_dir = data_dir / "ptp"
    mue_dir = data_dir / "mue"
    ptp, ptp_count, version = _load_ptp_for_quarter(ptp_dir, quarter)
    mue, mue_count = _load_mue_for_quarter(mue_dir, quarter)
    return QuarterTables(
        quarter=quarter,
        version=version,
        ptp=ptp,
        mue=mue,
        ptp_row_count=ptp_count,
        mue_row_count=mue_count,
    )


class HotReloadManager:
    """Manages immutable CatalogSnapshot instances with lock-free reader access.

    Readers access ``manager.snapshot`` directly with ZERO locking.
    Writers acquire ``_write_lock`` only while constructing a new immutable
    snapshot, then publish it with a single atomic reference swap:

        self._snapshot = new_snapshot
    """

    def __init__(
        self,
        data_dir: str | Path = Path("data/processed/ncci"),
        initial_quarters: Sequence[str] | None = None,
        initial_custom_rules: Sequence[CustomRuleSpec] = (),
        auto_load: bool = False,
    ) -> None:
        self.data_dir = Path(data_dir)
        self._write_lock = threading.Lock()
        self._history: list[ReloadEvent] = []
        self._reloading_quarters: set[str] = set()
        self._snapshot: CatalogSnapshot = CatalogSnapshot(
            version=0,
            created_at=time.time(),
            quarters={},
            custom_rules=(),
            compiled_custom=EMPTY_CUSTOM_RULES,
        )
        if auto_load:
            quarters = tuple(initial_quarters) if initial_quarters is not None else (ACTIVE_QUARTER,)
            self.load_initial(quarters=quarters, custom_rules=initial_custom_rules)

    @property
    def snapshot(self) -> CatalogSnapshot:
        """Lock-free single reference read of the active immutable CatalogSnapshot."""
        return self._snapshot

    @property
    def reload_history(self) -> tuple[ReloadEvent, ...]:
        """Immutable copy of recorded reload events."""
        with self._write_lock:
            return tuple(self._history)

    @property
    def is_reloading(self) -> bool:
        with self._write_lock:
            return bool(self._reloading_quarters)

    def discover_available_quarters(self) -> list[str]:
        """Scan data_dir for all available CMS quarter partitions."""
        found: set[str] = set()
        if not self.data_dir.exists():
            return []
        for path in self.data_dir.rglob("*.parquet"):
            q = _extract_quarter_from_path(path)
            if q:
                found.add(q)
        return sorted(found)

    def load_initial(
        self,
        quarters: Sequence[str] = (ACTIVE_QUARTER,),
        custom_rules: Sequence[CustomRuleSpec] = (),
    ) -> ReloadEvent:
        """Load initial active quarter(s) on startup, excluding staged quarters."""
        started = time.perf_counter()
        started_ts = time.time()
        loaded: dict[str, QuarterTables] = {}
        total_ptp = 0
        total_mue = 0

        for q in quarters:
            tables = load_quarter_tables(self.data_dir, q)
            loaded[q] = tables
            total_ptp += tables.ptp_row_count
            total_mue += tables.mue_row_count

        rules_tuple = tuple(custom_rules)
        compiled = compile_custom_rules(rules_tuple)

        with self._write_lock:
            new_version = self._snapshot.version + 1
            new_snapshot = CatalogSnapshot(
                version=new_version,
                created_at=time.time(),
                quarters=loaded,
                custom_rules=rules_tuple,
                compiled_custom=compiled,
            )
            self._snapshot = new_snapshot
            duration_ms = (time.perf_counter() - started) * 1000.0
            event = ReloadEvent(
                event_type="startup",
                quarter=",".join(quarters),
                version=",".join(loaded[q].version for q in quarters if q in loaded),
                snapshot_version=new_version,
                started_at=started_ts,
                completed_at=time.time(),
                duration_ms=round(duration_ms, 2),
                ptp_rows=total_ptp,
                mue_rows=total_mue,
                custom_rule_count=compiled.total_active,
            )
            self._history.append(event)
        return event

    def reload_quarter(self, quarter: str) -> ReloadEvent:
        """Load and atomically publish a CMS quarter into a new immutable CatalogSnapshot."""
        started = time.perf_counter()
        started_ts = time.time()
        with self._write_lock:
            self._reloading_quarters.add(quarter)
        try:
            tables = load_quarter_tables(self.data_dir, quarter)

            with self._write_lock:
                old = self._snapshot
                new_quarters = dict(old.quarters)
                new_quarters[quarter] = tables
                new_version = old.version + 1
                new_snapshot = CatalogSnapshot(
                    version=new_version,
                    created_at=time.time(),
                    quarters=new_quarters,
                    custom_rules=old.custom_rules,
                    compiled_custom=old.compiled_custom,
                )
                self._snapshot = new_snapshot
                duration_ms = (time.perf_counter() - started) * 1000.0
                event = ReloadEvent(
                    event_type="quarter_reload",
                    quarter=quarter,
                    version=tables.version,
                    snapshot_version=new_version,
                    started_at=started_ts,
                    completed_at=time.time(),
                    duration_ms=round(duration_ms, 2),
                    ptp_rows=tables.ptp_row_count,
                    mue_rows=tables.mue_row_count,
                    custom_rule_count=old.compiled_custom.total_active,
                )
                self._history.append(event)
                return event
        except Exception as exc:
            duration_ms = (time.perf_counter() - started) * 1000.0
            with self._write_lock:
                event = ReloadEvent(
                    event_type="quarter_reload",
                    quarter=quarter,
                    version=QUARTER_TO_VERSION.get(quarter, f"unknown-{quarter}"),
                    snapshot_version=self._snapshot.version,
                    started_at=started_ts,
                    completed_at=time.time(),
                    duration_ms=round(duration_ms, 2),
                    ptp_rows=0,
                    mue_rows=0,
                    custom_rule_count=self._snapshot.compiled_custom.total_active,
                    status="ERROR",
                    error=str(exc),
                )
                self._history.append(event)
            raise
        finally:
            with self._write_lock:
                self._reloading_quarters.discard(quarter)

    def reload_quarter_async(
        self,
        quarter: str,
        on_complete: Callable[[ReloadEvent], None] | None = None,
    ) -> threading.Thread:
        """Spawn a background daemon thread to hot-reload a quarter without blocking readers."""

        def _worker() -> None:
            try:
                event = self.reload_quarter(quarter)
                if on_complete is not None:
                    on_complete(event)
            except Exception:
                logger.exception("Background hot reload failed for quarter %s", quarter)

        thread = threading.Thread(
            target=_worker,
            name=f"ncci-reload-{quarter}",
            daemon=True,
        )
        thread.start()
        return thread

    def swap_custom_rules(self, rules: Sequence[CustomRuleSpec]) -> ReloadEvent:
        """Atomically swap active custom rules without reloading CMS quarter tables."""
        started = time.perf_counter()
        started_ts = time.time()
        rules_tuple = tuple(rules)
        compiled = compile_custom_rules(rules_tuple)

        with self._write_lock:
            old = self._snapshot
            new_version = old.version + 1
            new_snapshot = CatalogSnapshot(
                version=new_version,
                created_at=time.time(),
                quarters=old.quarters,
                custom_rules=rules_tuple,
                compiled_custom=compiled,
            )
            self._snapshot = new_snapshot
            duration_ms = (time.perf_counter() - started) * 1000.0
            event = ReloadEvent(
                event_type="custom_rules_swap",
                quarter="custom",
                version=f"custom-snap-v{new_version}",
                snapshot_version=new_version,
                started_at=started_ts,
                completed_at=time.time(),
                duration_ms=round(duration_ms, 2),
                ptp_rows=old.total_ptp_rows(),
                mue_rows=old.total_mue_rows(),
                custom_rule_count=compiled.total_active,
            )
            self._history.append(event)
            return event

    def register_quarter_tables(self, tables: QuarterTables) -> ReloadEvent:
        """Register pre-built in-memory QuarterTables via atomic swap (ideal for tests)."""
        started = time.perf_counter()
        started_ts = time.time()
        with self._write_lock:
            old = self._snapshot
            new_quarters = dict(old.quarters)
            new_quarters[tables.quarter] = tables
            new_version = old.version + 1
            new_snapshot = CatalogSnapshot(
                version=new_version,
                created_at=time.time(),
                quarters=new_quarters,
                custom_rules=old.custom_rules,
                compiled_custom=old.compiled_custom,
            )
            self._snapshot = new_snapshot
            duration_ms = (time.perf_counter() - started) * 1000.0
            event = ReloadEvent(
                event_type="register_tables",
                quarter=tables.quarter,
                version=tables.version,
                snapshot_version=new_version,
                started_at=started_ts,
                completed_at=time.time(),
                duration_ms=round(duration_ms, 2),
                ptp_rows=tables.ptp_row_count,
                mue_rows=tables.mue_row_count,
                custom_rule_count=old.compiled_custom.total_active,
            )
            self._history.append(event)
            return event

    def get_status(self) -> dict[str, Any]:
        """Return live catalog status suitable for API responses."""
        snap = self._snapshot
        available = self.discover_available_quarters()
        loaded = list(snap.loaded_quarters)
        staged = [q for q in available if q not in snap.quarters]
        quarter_details = {
            q: {
                "quarter": qt.quarter,
                "version": qt.version,
                "ptp_rows": qt.ptp_row_count,
                "mue_rows": qt.mue_row_count,
                "settings": sorted(set(qt.ptp.keys()) | set(qt.mue.keys())),
            }
            for q, qt in sorted(snap.quarters.items())
        }
        with self._write_lock:
            history = [
                {
                    "event_type": e.event_type,
                    "quarter": e.quarter,
                    "version": e.version,
                    "snapshot_version": e.snapshot_version,
                    "started_at": e.started_at,
                    "completed_at": e.completed_at,
                    "duration_ms": e.duration_ms,
                    "ptp_rows": e.ptp_rows,
                    "mue_rows": e.mue_rows,
                    "custom_rule_count": e.custom_rule_count,
                    "status": e.status,
                    "error": e.error,
                }
                for e in self._history
            ]
            reloading = sorted(self._reloading_quarters)

        return {
            "snapshot_version": snap.version,
            "loaded_quarters": loaded,
            "staged_quarters": staged,
            "available_quarters": available,
            "reloading_quarters": reloading,
            "custom_rule_count": snap.compiled_custom.total_active,
            "total_ptp_rows": snap.total_ptp_rows(),
            "total_mue_rows": snap.total_mue_rows(),
            "quarter_details": quarter_details,
            "reload_history": history,
        }
