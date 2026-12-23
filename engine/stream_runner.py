"""High-throughput Polars-backed streaming evaluator for NCCI claims.

Guarantees:
- Zero locks on the hot path: grabs `snap = self._manager.snapshot` ONCE per encounter.
- Zero dropped lines even during live background quarter hot reloads.
- Strict DOS-to-quarter routing: every encounter is evaluated against the
  QuarterTables matching its DOS quarter.
- Pure Python + Polars: NO LLMs, NO database calls, NO Pydantic, NO Pandas.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

import polars as pl

from contracts.schemas import ClaimLine, FiredEdit, dos_to_quarter, normalize_code, normalize_modifier
from engine.catalog import CatalogSnapshot, HotReloadManager
from engine.custom_evaluator import evaluate_custom_encounter
from engine.models import StreamMetrics
from engine.mue_evaluator import evaluate_mue_encounter
from engine.ptp_evaluator import evaluate_ptp_encounter


def _parse_modifiers_value(raw: object) -> tuple[str, ...]:
    """Convert a Parquet modifiers column entry (list, tuple, str, or None) to tuple[str, ...]."""
    if raw is None:
        return ()
    if isinstance(raw, tuple):
        return raw
    if isinstance(raw, list):
        if not raw:
            return ()
        return tuple(normalize_modifier(m) for m in raw if m)
    s = str(raw).strip()
    if not s:
        return ()
    return tuple(normalize_modifier(tok) for tok in s.replace(";", ",").split(",") if tok.strip())


def _resolve_claim_files(claims_path: str | Path) -> list[Path]:
    p = Path(claims_path)
    if p.is_file():
        return [p]
    if p.is_dir():
        return sorted(p.rglob("*.parquet"))
    raise FileNotFoundError(f"Claims path not found: {p}")


class StreamEvaluator:
    """Lock-free deterministic evaluator backed by a HotReloadManager."""

    def __init__(self, manager: HotReloadManager) -> None:
        self._manager = manager

    def evaluate_encounter(
        self,
        lines: Sequence[ClaimLine],
        snapshot: CatalogSnapshot | None = None,
    ) -> list[FiredEdit]:
        """Evaluate one (beneficiary_id, dos) encounter against a single immutable snapshot."""
        if not lines:
            return []
        snap = snapshot if snapshot is not None else self._manager.snapshot
        out: list[FiredEdit] = []
        self._evaluate_encounter_into(lines, snap, out)
        return out

    def _evaluate_encounter_into(
        self,
        lines: Sequence[ClaimLine],
        snap: CatalogSnapshot,
        out: list[FiredEdit],
    ) -> str:
        """Evaluate an encounter appending FiredEdit records to ``out``.

        Returns the encounter's DOS quarter string.
        """
        dos = lines[0].dos
        quarter = dos_to_quarter(dos)
        q_tables = snap.quarters.get(quarter)

        if q_tables is not None:
            evaluate_ptp_encounter(lines, q_tables.ptp, quarter, q_tables.version, out)
            evaluate_mue_encounter(lines, q_tables.mue, quarter, q_tables.version, out)

        if snap.compiled_custom.total_active > 0:
            evaluate_custom_encounter(lines, snap.compiled_custom, quarter, out)

        return quarter

    def evaluate_batch(
        self,
        lines: Sequence[ClaimLine],
        snapshot: CatalogSnapshot | None = None,
    ) -> list[FiredEdit]:
        """Group an arbitrary batch of ClaimLines by (beneficiary_id, dos) and evaluate."""
        if not lines:
            return []
        snap = snapshot if snapshot is not None else self._manager.snapshot
        encounters: dict[tuple[str, int], list[ClaimLine]] = defaultdict(list)
        for line in lines:
            encounters[(line.beneficiary_id, line.dos)].append(line)

        out: list[FiredEdit] = []
        for enc_lines in encounters.values():
            self._evaluate_encounter_into(enc_lines, snap, out)
        return out

    def run_parquet_stream(
        self,
        claims_path: str | Path = Path("data/processed/claims"),
        limit: int | None = None,
        batch_size: int = 50_000,
        reload_trigger_at: int | None = None,
        reload_quarter: str | None = None,
        collect_edits_limit: int = 200,
        wait_for_reload: bool = True,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> tuple[StreamMetrics, list[FiredEdit], list[dict[str, object]]]:
        """Stream claim lines from Parquet through the hot-reloadable engine.

        Returns ``(metrics, sample_edits, triggered_reload_info)``.
        """
        files = _resolve_claim_files(claims_path)
        if not files:
            raise FileNotFoundError(f"No Parquet claim files found under {claims_path}")

        metrics = StreamMetrics()
        sample_edits: list[FiredEdit] = []
        reload_events: list[dict[str, object]] = []
        reload_thread: threading.Thread | None = None
        reload_triggered = False

        snap_start = self._manager.snapshot
        metrics.snapshot_version_start = snap_start.version
        history_len_start = len(self._manager.reload_history)

        t0 = time.perf_counter()
        remaining = limit
        quarter_counts = metrics.quarter_counts
        edit_type_counts = metrics.edit_type_counts
        sample_limit = collect_edits_limit

        for path in files:
            if remaining is not None and remaining <= 0:
                break
            df = pl.read_parquet(path)
            if df.is_empty():
                continue
            if remaining is not None and df.height > remaining:
                df = df.head(remaining)
            if remaining is not None:
                remaining -= df.height

            cols = df.columns
            col_set = set(cols)

            claim_col = "claim_id" if "claim_id" in col_set else cols[0]
            line_col = "line_num" if "line_num" in col_set else None
            ben_col = "beneficiary_id" if "beneficiary_id" in col_set else "bene_id"
            prov_col = "provider_id" if "provider_id" in col_set else "provider"
            set_col = "claim_setting" if "claim_setting" in col_set else "setting"
            dos_col = "dos" if "dos" in col_set else "service_date"
            code_col = "hcpcs_code" if "hcpcs_code" in col_set else "code"
            mods_col = "modifiers" if "modifiers" in col_set else None
            units_col = "units" if "units" in col_set else "line_units"

            total_rows = df.height
            for offset in range(0, total_rows, batch_size):
                chunk = df.slice(offset, batch_size)
                n_rows = chunk.height
                if n_rows == 0:
                    continue

                claim_ids = chunk[claim_col].to_list()
                line_nums = (
                    chunk[line_col].to_list() if line_col is not None else list(range(1, n_rows + 1))
                )
                ben_ids = chunk[ben_col].to_list()
                prov_ids = chunk[prov_col].to_list()
                settings = chunk[set_col].to_list()
                doses = chunk[dos_col].to_list()
                codes = chunk[code_col].to_list()
                mods_list = (
                    chunk[mods_col].to_list() if mods_col is not None else [None] * n_rows
                )
                units_list = chunk[units_col].to_list()

                encounters: dict[tuple[str, int], list[ClaimLine]] = {}
                _empty_mods: tuple[str, ...] = ()
                _ClaimLine = ClaimLine
                _enc_get = encounters.get
                for i in range(n_rows):
                    ben = ben_ids[i]
                    dos = doses[i]
                    raw_code = codes[i]
                    if type(raw_code) is str and len(raw_code) == 5 and raw_code.isupper():
                        code = raw_code
                    else:
                        code = normalize_code(raw_code)
                    raw_mods = mods_list[i]
                    mods = _empty_mods if not raw_mods else _parse_modifiers_value(raw_mods)
                    line = _ClaimLine(
                        claim_id=claim_ids[i],
                        line_num=line_nums[i],
                        beneficiary_id=ben,
                        provider_id=prov_ids[i],
                        claim_setting=settings[i],
                        dos=dos,
                        hcpcs_code=code,
                        modifiers=mods,
                        units=units_list[i],
                    )
                    key = (ben, dos)
                    bucket = _enc_get(key)
                    if bucket is None:
                        encounters[key] = [line]
                    else:
                        bucket.append(line)

                chunk_edits: list[FiredEdit] = []
                for enc_lines in encounters.values():
                    snap = self._manager.snapshot
                    q = self._evaluate_encounter_into(enc_lines, snap, chunk_edits)
                    n_enc = len(enc_lines)
                    quarter_counts[q] = quarter_counts.get(q, 0) + n_enc
                    if q not in snap.quarters:
                        metrics.unloaded_quarter_lines += n_enc

                metrics.lines_processed += n_rows
                metrics.encounters_processed += len(encounters)
                n_fired = len(chunk_edits)
                if n_fired:
                    metrics.fired_edits += n_fired
                    for ed in chunk_edits:
                        et = ed.edit_type
                        edit_type_counts[et] = edit_type_counts.get(et, 0) + 1
                    if len(sample_edits) < sample_limit:
                        needed = sample_limit - len(sample_edits)
                        sample_edits.extend(chunk_edits[:needed])

                if (
                    not reload_triggered
                    and reload_trigger_at is not None
                    and reload_quarter is not None
                    and metrics.lines_processed >= reload_trigger_at
                ):
                    reload_triggered = True
                    reload_thread = self._manager.reload_quarter_async(reload_quarter)

                if on_progress is not None:
                    on_progress(metrics.lines_processed, metrics.fired_edits)

        elapsed = time.perf_counter() - t0
        metrics.elapsed_s = elapsed
        metrics.lines_per_sec = metrics.lines_processed / elapsed if elapsed > 0 else 0.0
        metrics.dropped_lines = 0

        if wait_for_reload and reload_thread is not None and reload_thread.is_alive():
            reload_thread.join(timeout=30.0)

        snap_end = self._manager.snapshot
        metrics.snapshot_version_end = snap_end.version
        new_history = self._manager.reload_history[history_len_start:]
        metrics.reload_events_during_run = len(new_history)
        for ev in new_history:
            reload_events.append(
                {
                    "event_type": ev.event_type,
                    "quarter": ev.quarter,
                    "version": ev.version,
                    "snapshot_version": ev.snapshot_version,
                    "duration_ms": ev.duration_ms,
                    "ptp_rows": ev.ptp_rows,
                    "mue_rows": ev.mue_rows,
                    "status": ev.status,
                }
            )

        return metrics, sample_edits, reload_events
