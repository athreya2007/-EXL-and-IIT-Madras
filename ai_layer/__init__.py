"""Tier 2 on-demand AI layer powered exclusively by Google Gemini (google-genai) + Policy RAG.

Hot-path purity: NOTHING in this package is imported or executed inside `engine/`.
"""

from ai_layer.copilot_agent import (
    DEFAULT_GEMINI_EMBED_MODEL,
    DEFAULT_GEMINI_MODEL,
    ClaimsCopilotAgent,
    RuleCompilationResult,
    compile_rule_deterministic,
)
from ai_layer.policy_rag import (
    DEFAULT_POLICIES_DIR,
    DEFAULT_QDRANT_PATH,
    PolicyChunk,
    PolicyRAGStore,
    get_default_rag_store,
)

__all__ = [
    "DEFAULT_GEMINI_MODEL",
    "DEFAULT_GEMINI_EMBED_MODEL",
    "DEFAULT_POLICIES_DIR",
    "DEFAULT_QDRANT_PATH",
    "PolicyChunk",
    "PolicyRAGStore",
    "get_default_rag_store",
    "ClaimsCopilotAgent",
    "RuleCompilationResult",
    "compile_rule_deterministic",
]
