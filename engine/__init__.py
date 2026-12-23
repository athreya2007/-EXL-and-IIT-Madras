"""Deterministic, lock-free NCCI editing engine package."""

from engine.catalog import CatalogSnapshot, HotReloadManager, QuarterTables, load_quarter_tables
from engine.custom_evaluator import CompiledCustomRules, compile_custom_rules, evaluate_custom_encounter
from engine.models import (
    MUEEntry,
    PTPEntry,
    ReloadEvent,
    StreamMetrics,
    find_bypass_modifiers,
    has_bypass_modifier,
    parse_mai,
)
from engine.mue_evaluator import evaluate_mue_encounter, extract_mai
from engine.ptp_evaluator import evaluate_ptp_encounter
from engine.stream_runner import StreamEvaluator

__all__ = [
    "CatalogSnapshot",
    "CompiledCustomRules",
    "HotReloadManager",
    "MUEEntry",
    "PTPEntry",
    "QuarterTables",
    "ReloadEvent",
    "StreamEvaluator",
    "StreamMetrics",
    "compile_custom_rules",
    "evaluate_custom_encounter",
    "evaluate_mue_encounter",
    "evaluate_ptp_encounter",
    "extract_mai",
    "find_bypass_modifiers",
    "has_bypass_modifier",
    "load_quarter_tables",
    "parse_mai",
]
