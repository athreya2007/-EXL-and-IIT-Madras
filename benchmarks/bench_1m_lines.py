"""1,000,000-line streaming benchmark with live background hot reload of 2027Q1.

Usage:
    python benchmarks/bench_1m_lines.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts.schemas import ACTIVE_QUARTER, STAGING_QUARTER
from engine.catalog import HotReloadManager
from engine.stream_runner import StreamEvaluator


def main() -> int:
    ncci_dir = ROOT / "data" / "processed" / "ncci"
    claims_dir = ROOT / "data" / "processed" / "claims"

    if not ncci_dir.exists() or not claims_dir.exists():
        print(
            f"ERROR: Missing normalized data under {ROOT / 'data' / 'processed'}.\n"
            "Run scripts/prepare_data.py first."
        )
        return 1

    print("=" * 72)
    print("NCCI Deterministic Engine — 1,000,000-Line Live Hot-Reload Benchmark")
    print("=" * 72)

    manager = HotReloadManager(data_dir=ncci_dir)
    startup_ev = manager.load_initial(quarters=(ACTIVE_QUARTER,))
    print(
        f"Startup loaded {ACTIVE_QUARTER} ({startup_ev.version}): "
        f"PTP={startup_ev.ptp_rows:,} rows, MUE={startup_ev.mue_rows:,} rows "
        f"in {startup_ev.duration_ms:.1f} ms (snapshot v{startup_ev.snapshot_version})"
    )

    available = manager.discover_available_quarters()
    staged = [q for q in available if q not in manager.snapshot.quarters]
    print(f"Available quarters on disk: {available} | Staged (unloaded): {staged}")

    reload_q = STAGING_QUARTER if STAGING_QUARTER in staged else None
    if reload_q:
        print(f"Will trigger background hot reload of {reload_q} at line 400,000...")
    else:
        print(f"NOTE: {STAGING_QUARTER} not found on disk; running without mid-stream reload.")

    evaluator = StreamEvaluator(manager)
    metrics, samples, reload_events = evaluator.run_parquet_stream(
        claims_path=claims_dir,
        limit=1_000_000,
        batch_size=50_000,
        reload_trigger_at=400_000 if reload_q else None,
        reload_quarter=reload_q,
        collect_edits_limit=10,
        wait_for_reload=True,
    )

    print("-" * 72)
    print(f"Lines processed:        {metrics.lines_processed:,}")
    print(f"Encounters processed:   {metrics.encounters_processed:,}")
    print(f"Elapsed time:           {metrics.elapsed_s:.3f} s (target 5-18s, max 60.0s)")
    print(f"Throughput:             {metrics.lines_per_sec:,.0f} lines/sec")
    print(f"Fired edits:            {metrics.fired_edits:,}")
    print(f"Dropped lines:          {metrics.dropped_lines}")
    print(f"Snapshot versions:      v{metrics.snapshot_version_start} -> v{metrics.snapshot_version_end}")
    print(f"Quarter routing counts: {metrics.quarter_counts}")
    print(f"Edit type breakdown:    {metrics.edit_type_counts}")
    print(f"Unloaded-quarter lines: {metrics.unloaded_quarter_lines:,}")
    if reload_events:
        print(f"Reload events during run: {reload_events}")
    if samples:
        print("-" * 72)
        print("Sample fired edit:")
        s = samples[0]
        print(f"  [{s.edit_type}] {s.rule_id} ({s.cms_table_version}): {s.explanation}")
    print("=" * 72)

    assert metrics.dropped_lines == 0, f"Expected 0 dropped lines, got {metrics.dropped_lines}"
    assert metrics.elapsed_s < 60.0, f"Benchmark exceeded 60s SLA: {metrics.elapsed_s:.2f}s"
    print("PASS: Benchmark completed within SLA with 0 dropped lines.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
