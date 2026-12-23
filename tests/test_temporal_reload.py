"""Concurrent 100k-line streaming test with live background hot reload of 2027Q1."""

from __future__ import annotations

from pathlib import Path

import pytest

from contracts.schemas import ACTIVE_QUARTER, STAGING_QUARTER, dos_to_quarter
from engine.catalog import HotReloadManager
from engine.stream_runner import StreamEvaluator

CLAIMS_PATH = Path("data/processed/claims/claims_1000k.parquet")
NCCI_DIR = Path("data/processed/ncci")


@pytest.mark.skipif(
    not CLAIMS_PATH.exists() or not NCCI_DIR.exists(),
    reason="Normalized CMS or claims Parquet data not found",
)
def test_concurrent_100k_stream_with_live_2027q1_hot_reload() -> None:
    manager = HotReloadManager(data_dir=NCCI_DIR, auto_load=False)
    init_event = manager.load_initial(quarters=(ACTIVE_QUARTER,))
    assert ACTIVE_QUARTER in manager.snapshot.loaded_quarters
    assert STAGING_QUARTER not in manager.snapshot.loaded_quarters
    initial_version = init_event.snapshot_version

    evaluator = StreamEvaluator(manager)
    metrics, sample_edits, _timeline = evaluator.run_parquet_stream(
        claims_path=CLAIMS_PATH,
        limit=100_000,
        batch_size=25_000,
        reload_trigger_at=40_000,
        reload_quarter=STAGING_QUARTER,
        collect_edits_limit=500,
        wait_for_reload=True,
    )

    assert metrics.lines_processed == 100_000
    assert metrics.dropped_lines == 0
    assert metrics.elapsed_s > 0
    assert metrics.lines_per_sec > 0

    snap = manager.snapshot
    assert ACTIVE_QUARTER in snap.loaded_quarters
    assert STAGING_QUARTER in snap.loaded_quarters
    assert snap.version > initial_version
    assert len(manager.reload_history) >= 2

    for edit in sample_edits:
        expected_q = dos_to_quarter(edit.dos)
        if edit.quarter in (ACTIVE_QUARTER, STAGING_QUARTER):
            assert edit.quarter == expected_q
            assert edit.cms_table_version
