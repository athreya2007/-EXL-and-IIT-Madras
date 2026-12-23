"""Unified facade module exporting fast O(1) PTP, MUE, and custom evaluators.

ZERO google.genai, ZERO RAG, ZERO LLM, ZERO Pydantic, ZERO Pandas on the hot path.
"""

from engine.custom_evaluator import (
    EMPTY_CUSTOM_RULES,
    CompiledCustomRules,
    compile_custom_rules,
    evaluate_custom_encounter,
)
from engine.explainer import (
    build_custom_exclusion_edit,
    build_custom_modifier_edit,
    build_custom_mue_edit,
    build_custom_ptp_edit,
    build_mue_edit,
    build_ptp_edit,
)
from engine.mue_evaluator import MUETable, evaluate_mue_encounter, extract_mai
from engine.ptp_evaluator import PTPTable, evaluate_ptp_encounter

__all__ = [
    "EMPTY_CUSTOM_RULES",
    "CompiledCustomRules",
    "MUETable",
    "PTPTable",
    "build_custom_exclusion_edit",
    "build_custom_modifier_edit",
    "build_custom_mue_edit",
    "build_custom_ptp_edit",
    "build_mue_edit",
    "build_ptp_edit",
    "compile_custom_rules",
    "evaluate_custom_encounter",
    "evaluate_mue_encounter",
    "evaluate_ptp_encounter",
    "extract_mai",
]
