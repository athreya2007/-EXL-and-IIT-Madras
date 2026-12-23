"""Tests for the Smart Rule Studio modules:
- DSL Pydantic & builder round-trip (preserving leading-zero CPT/HCPCS)
- Static conflict & duplicate detection (active custom rules + CMS snapshot)
- SQLite WAL immutable versioning, diff, publish, and rollback
- Historical shadow dry-run simulation
"""

from __future__ import annotations

from pathlib import Path

from contracts.schemas import ClaimLine, CustomRuleSpec
from rules.conflict_detector import check_conflicts
from rules.dsl import RuleDSL, dsl_to_spec, normalize_setting, spec_to_dsl, validate_rule_spec
from rules.repository import RuleRepository
from rules.simulator import simulate_rule_impact


class TestDSLRoundTrip:
    def test_dsl_round_trip_and_pydantic(self) -> None:
        dsl = RuleDSL(
            rule_id="TEST-RT-001",
            name="Leading Zero Round Trip",
            rule_type="PTP_PAIR",
            setting=normalize_setting("practitioner"),
            effective_date=20261001,
            deletion_date=99991231,
            col1_code="00100",
            col2_code="00103",
            modifier_indicator=1,
        )
        spec = dsl.to_spec()
        assert validate_rule_spec(spec) == []
        pyd = spec_to_dsl(spec)
        assert pyd.col1_code == "00100"
        assert pyd.col2_code == "00103"
        restored = dsl_to_spec(pyd, rule_id="TEST-RT-001")
        assert restored.col1_code == "00100"
        assert restored.modifier_indicator == 1


class TestConflictDetector:
    def _ptp(
        self,
        rule_id: str,
        col1: str = "99213",
        col2: str = "93000",
        ind: int = 0,
        eff: int = 20261001,
        dele: int = 20261231,
        setting: str = "practitioner",
    ) -> CustomRuleSpec:
        return CustomRuleSpec(
            rule_id=rule_id,
            version=1,
            name=rule_id,
            rule_type="PTP_PAIR",
            status="ACTIVE",
            setting=setting,
            effective_date=eff,
            deletion_date=dele,
            col1_code=col1,
            col2_code=col2,
            modifier_indicator=ind,
        )

    def _mue(
        self,
        rule_id: str,
        code: str = "97110",
        val: int = 4,
        mai: int = 1,
        setting: str = "practitioner",
    ) -> CustomRuleSpec:
        return CustomRuleSpec(
            rule_id=rule_id,
            version=1,
            name=rule_id,
            rule_type="MUE_LIMIT",
            status="ACTIVE",
            setting=setting,
            effective_date=20261001,
            deletion_date=20261231,
            col1_code=code,
            mue_value=val,
            mai=mai,
        )

    def test_self_reference_detected(self) -> None:
        report = check_conflicts(self._ptp("R-SELF", col1="99213", col2="99213"))
        assert report.has_conflicts
        assert report.has_blocking_conflicts
        assert any(c.conflict_type == "SELF_REFERENCE" for c in report.conflicts)

    def test_exact_duplicate_and_contradiction(self) -> None:
        existing = self._ptp("R-EXIST", ind=0)
        dup_report = check_conflicts(self._ptp("R-DUP", ind=0), active_rules=[existing])
        assert dup_report.has_conflicts
        assert any(c.conflict_type == "DUPLICATE" for c in dup_report.conflicts)

        contra_report = check_conflicts(self._ptp("R-CONTRA", ind=1), active_rules=[existing])
        assert contra_report.has_conflicts
        assert any(c.conflict_type == "CONTRADICTION" for c in contra_report.conflicts)

    def test_mue_stricter_and_looser_detected(self) -> None:
        existing = self._mue("R-MUE-BASE", val=4)
        assert any(
            c.conflict_type == "STRICTER"
            for c in check_conflicts(self._mue("R-STRICT", val=2), active_rules=[existing]).conflicts
        )
        assert any(
            c.conflict_type == "LOOSER"
            for c in check_conflicts(self._mue("R-LOOSE", val=6), active_rules=[existing]).conflicts
        )


class TestRepositoryImmutableVersioning:
    def test_create_publish_update_diff_rollback(self, tmp_path: Path) -> None:
        repo = RuleRepository(db_path=tmp_path / "rules_test.db")
        assert repo.get_latest("NON-EXISTENT") is None

        v1_spec = CustomRuleSpec(
            rule_id="CUST-VER-001",
            version=1,
            name="Cap 97110",
            rule_type="MUE_LIMIT",
            status="DRAFT",
            setting="practitioner",
            effective_date=20261001,
            deletion_date=99991231,
            col1_code="97110",
            mue_value=4,
            mai=1,
        )
        created = repo.create(v1_spec, change_note="initial draft")
        assert created.version == 1

        published = repo.publish("CUST-VER-001", version=1, change_note="go live")
        assert published.status == "ACTIVE"
        assert len(repo.list_active()) == 1

        v2_spec = CustomRuleSpec(
            rule_id="CUST-VER-001",
            version=1,
            name="Cap 97110 Tighter",
            rule_type="MUE_LIMIT",
            status="ACTIVE",
            setting="practitioner",
            effective_date=20261001,
            deletion_date=99991231,
            col1_code="97110",
            mue_value=2,
            mai=2,
        )
        updated = repo.update("CUST-VER-001", v2_spec, status="ACTIVE", change_note="tighten")
        assert updated.version > published.version
        assert updated.mue_value == 2

        history = repo.get_history("CUST-VER-001")
        assert len(history) >= 3
        hist_v1 = repo.get_version("CUST-VER-001", 1)
        assert hist_v1 is not None and hist_v1.mue_value == 4

        diff = repo.diff_versions("CUST-VER-001", 1, updated.version)
        assert "mue_value" in str(diff)

        rolled_back = repo.rollback("CUST-VER-001", 1, activate=True)
        assert rolled_back.version > updated.version
        assert rolled_back.mue_value == 4
        assert rolled_back.status == "ACTIVE"
        assert len(repo.get_history("CUST-VER-001")) == len(history) + 1


class TestSimulator:
    def test_simulate_mue_cross_claim_impact(self) -> None:
        lines = [
            ClaimLine("C1", 1, "B1", "P1", "practitioner", 20261015, "99213", (), 1),
            ClaimLine("C1", 2, "B1", "P1", "practitioner", 20261015, "93000", (), 1),
            ClaimLine("C2", 1, "B2", "P1", "practitioner", 20261016, "97140", (), 2),
            ClaimLine("C3", 1, "B2", "P1", "practitioner", 20261016, "97140", (), 2),
        ]
        candidate = CustomRuleSpec(
            rule_id="SIM-MUE-97140",
            version=1,
            name="Sim MUE 97140",
            rule_type="MUE_LIMIT",
            status="DRAFT",
            setting="practitioner",
            effective_date=20261001,
            deletion_date=99991231,
            col1_code="97140",
            mue_value=2,
            mai=2,
        )
        report = simulate_rule_impact(candidate, claim_lines=lines)
        assert report.rule_id == "SIM-MUE-97140"
        assert report.lines_evaluated == 4
        assert report.newly_fired_count >= 1
        assert report.after_edit_count > report.before_edit_count
        assert len(report.samples_newly_fired) >= 1
