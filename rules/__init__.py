"""Smart Rule Studio backend: DSL helpers, conflict detector, repository, simulator.

Note: Natural-language rule compilation lives in ``ai_layer.copilot_agent``.
"""

from rules.conflict_detector import check_conflicts
from rules.dsl import (
    PydanticRuleDSL,
    RuleDSL,
    dsl_to_spec,
    generate_rule_id,
    normalize_modifiers,
    normalize_setting,
    spec_to_dsl,
    validate_rule_spec,
)
from rules.repository import DEFAULT_DB_PATH, RuleRepository
from rules.simulator import simulate_rule_impact

__all__ = [
    "DEFAULT_DB_PATH",
    "PydanticRuleDSL",
    "RuleDSL",
    "RuleRepository",
    "check_conflicts",
    "dsl_to_spec",
    "generate_rule_id",
    "normalize_modifiers",
    "normalize_setting",
    "simulate_rule_impact",
    "spec_to_dsl",
    "validate_rule_spec",
]
