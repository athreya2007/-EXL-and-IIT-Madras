"""SQLite WAL-mode immutable rule version store.

Design invariant:
  - Historical version rows in ``rule_versions`` are STRICTLY APPEND-ONLY (immutable).
  - Updates, publishes, retirements, and rollbacks ALWAYS insert a new version row
    with ``version = prev_max + 1`` and advance the ``rule_heads`` pointer table.
  - All SQLite connections are closed explicitly via ``_session()`` (Windows-safe).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contracts.schemas import CustomRuleSpec
from rules.dsl import RuleDSL

DEFAULT_DB_PATH = Path("data/rules.db")

_DIFF_FIELDS = (
    "name",
    "rule_type",
    "status",
    "setting",
    "effective_date",
    "deletion_date",
    "col1_code",
    "col2_code",
    "modifier_indicator",
    "mue_value",
    "mai",
    "required_modifiers",
    "action",
    "description",
    "rationale",
    "source_text",
    "compiler_backend",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RuleRepository:
    """Thread-safe SQLite WAL-mode immutable rule version repository."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._session() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rule_versions (
                    rule_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    rule_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    setting TEXT NOT NULL,
                    effective_date INTEGER NOT NULL,
                    deletion_date INTEGER NOT NULL,
                    col1_code TEXT NOT NULL DEFAULT '',
                    col2_code TEXT NOT NULL DEFAULT '',
                    modifier_indicator INTEGER NOT NULL DEFAULT 0,
                    mue_value INTEGER NOT NULL DEFAULT 0,
                    mai INTEGER NOT NULL DEFAULT 1,
                    required_modifiers_json TEXT NOT NULL DEFAULT '[]',
                    action TEXT NOT NULL DEFAULT 'DENY',
                    description TEXT NOT NULL DEFAULT '',
                    rationale TEXT NOT NULL DEFAULT '',
                    source_text TEXT NOT NULL DEFAULT '',
                    compiler_backend TEXT NOT NULL DEFAULT 'deterministic_fallback',
                    change_note TEXT NOT NULL DEFAULT '',
                    rolled_back_from_version INTEGER,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (rule_id, version)
                );

                CREATE TABLE IF NOT EXISTS rule_heads (
                    rule_id TEXT PRIMARY KEY,
                    latest_version INTEGER NOT NULL,
                    active_version INTEGER,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (rule_id, latest_version) REFERENCES rule_versions (rule_id, version)
                );

                CREATE INDEX IF NOT EXISTS idx_rule_versions_status ON rule_versions(status);
                """
            )

    @staticmethod
    def _row_to_spec(row: sqlite3.Row) -> CustomRuleSpec:
        mods = tuple(json.loads(row["required_modifiers_json"] or "[]"))
        return CustomRuleSpec(
            rule_id=row["rule_id"],
            version=int(row["version"]),
            name=row["name"],
            rule_type=row["rule_type"],
            status=row["status"],
            setting=row["setting"],
            effective_date=int(row["effective_date"]),
            deletion_date=int(row["deletion_date"]),
            col1_code=row["col1_code"],
            col2_code=row["col2_code"],
            modifier_indicator=int(row["modifier_indicator"]),
            mue_value=int(row["mue_value"]),
            mai=int(row["mai"]),
            required_modifiers=mods,
            action=row["action"],
            description=row["description"],
            rationale=row["rationale"],
            source_text=row["source_text"],
            compiler_backend=row["compiler_backend"],
        )

    def _insert_immutable_version(
        self,
        conn: sqlite3.Connection,
        spec: CustomRuleSpec,
        *,
        version: int,
        status: str,
        change_note: str,
        rolled_back_from: int | None = None,
    ) -> CustomRuleSpec:
        now = _utc_now_iso()
        frozen = RuleDSL.from_spec(spec).to_spec(version=version, status=status)
        conn.execute(
            """
            INSERT INTO rule_versions (
                rule_id, version, name, rule_type, status, setting,
                effective_date, deletion_date, col1_code, col2_code,
                modifier_indicator, mue_value, mai, required_modifiers_json,
                action, description, rationale, source_text,
                compiler_backend, change_note, rolled_back_from_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                frozen.rule_id,
                frozen.version,
                frozen.name,
                frozen.rule_type,
                frozen.status,
                frozen.setting,
                frozen.effective_date,
                frozen.deletion_date,
                frozen.col1_code,
                frozen.col2_code,
                frozen.modifier_indicator,
                frozen.mue_value,
                frozen.mai,
                json.dumps(list(frozen.required_modifiers)),
                frozen.action,
                frozen.description,
                frozen.rationale,
                frozen.source_text,
                frozen.compiler_backend,
                change_note,
                rolled_back_from,
                now,
            ),
        )
        head = conn.execute(
            "SELECT active_version FROM rule_heads WHERE rule_id = ?",
            (frozen.rule_id,),
        ).fetchone()
        if status == "ACTIVE":
            active_ver: int | None = version
        elif status == "RETIRED":
            active_ver = None
        else:
            active_ver = head["active_version"] if head else None

        conn.execute(
            """
            INSERT INTO rule_heads (rule_id, latest_version, active_version, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(rule_id) DO UPDATE SET
                latest_version = excluded.latest_version,
                active_version = excluded.active_version,
                updated_at = excluded.updated_at
            """,
            (frozen.rule_id, version, active_ver, now),
        )
        return frozen

    def create(
        self,
        rule: CustomRuleSpec | RuleDSL,
        *,
        status: str | None = None,
        change_note: str = "Initial rule creation",
    ) -> CustomRuleSpec:
        dsl = RuleDSL.from_spec(rule) if isinstance(rule, CustomRuleSpec) else rule.normalize()
        errors = dsl.validate()
        if errors:
            raise ValueError(f"Invalid rule: {'; '.join(errors)}")
        target_status = (status or dsl.status or "DRAFT").upper()
        spec = dsl.to_spec(version=1, status=target_status)

        with self._lock, self._session() as conn:
            existing = conn.execute(
                "SELECT 1 FROM rule_heads WHERE rule_id = ?",
                (spec.rule_id,),
            ).fetchone()
            if existing is not None:
                raise ValueError(f"Rule {spec.rule_id!r} already exists; use update() to create a new version.")
            return self._insert_immutable_version(
                conn, spec, version=1, status=target_status, change_note=change_note
            )

    def update(
        self,
        rule_id: str,
        rule: CustomRuleSpec | RuleDSL,
        *,
        status: str | None = None,
        change_note: str = "Rule updated",
    ) -> CustomRuleSpec:
        dsl = RuleDSL.from_spec(rule) if isinstance(rule, CustomRuleSpec) else rule.normalize()
        dsl.rule_id = rule_id.strip().upper()
        errors = dsl.validate()
        if errors:
            raise ValueError(f"Invalid rule: {'; '.join(errors)}")
        target_status = (status or dsl.status or "DRAFT").upper()

        with self._lock, self._session() as conn:
            head = conn.execute(
                "SELECT latest_version FROM rule_heads WHERE rule_id = ?",
                (dsl.rule_id,),
            ).fetchone()
            if head is None:
                raise KeyError(f"Rule {dsl.rule_id!r} not found")
            next_version = int(head["latest_version"]) + 1
            spec = dsl.to_spec(version=next_version, status=target_status)
            return self._insert_immutable_version(
                conn, spec, version=next_version, status=target_status, change_note=change_note
            )

    def publish(
        self,
        rule_id: str,
        *,
        version: int | None = None,
        change_note: str = "Published to active engine",
    ) -> CustomRuleSpec:
        rid = rule_id.strip().upper()
        with self._lock, self._session() as conn:
            head = conn.execute(
                "SELECT latest_version FROM rule_heads WHERE rule_id = ?",
                (rid,),
            ).fetchone()
            if head is None:
                raise KeyError(f"Rule {rid!r} not found")
            latest_ver = int(head["latest_version"])
            src_ver = version if version is not None else latest_ver
            row = conn.execute(
                "SELECT * FROM rule_versions WHERE rule_id = ? AND version = ?",
                (rid, src_ver),
            ).fetchone()
            if row is None:
                raise KeyError(f"Rule {rid!r} version {src_ver} not found")
            src_spec = self._row_to_spec(row)
            return self._insert_immutable_version(
                conn,
                src_spec,
                version=latest_ver + 1,
                status="ACTIVE",
                change_note=change_note,
            )

    def rollback(
        self,
        rule_id: str,
        target_version: int,
        *,
        activate: bool = True,
        change_note: str | None = None,
    ) -> CustomRuleSpec:
        rid = rule_id.strip().upper()
        with self._lock, self._session() as conn:
            head = conn.execute(
                "SELECT latest_version FROM rule_heads WHERE rule_id = ?",
                (rid,),
            ).fetchone()
            if head is None:
                raise KeyError(f"Rule {rid!r} not found")
            row = conn.execute(
                "SELECT * FROM rule_versions WHERE rule_id = ? AND version = ?",
                (rid, target_version),
            ).fetchone()
            if row is None:
                raise KeyError(f"Rule {rid!r} version {target_version} not found")
            src_spec = self._row_to_spec(row)
            next_version = int(head["latest_version"]) + 1
            new_status = "ACTIVE" if activate else src_spec.status
            note = change_note or f"Rollback to version {target_version}"
            return self._insert_immutable_version(
                conn,
                src_spec,
                version=next_version,
                status=new_status,
                change_note=note,
                rolled_back_from=target_version,
            )

    def get_version(self, rule_id: str, version: int) -> CustomRuleSpec:
        rid = rule_id.strip().upper()
        with self._lock, self._session() as conn:
            row = conn.execute(
                "SELECT * FROM rule_versions WHERE rule_id = ? AND version = ?",
                (rid, version),
            ).fetchone()
            if row is None:
                raise KeyError(f"Rule {rid!r} version {version} not found")
            return self._row_to_spec(row)

    def get_latest(self, rule_id: str) -> CustomRuleSpec | None:
        """Return the latest version snapshot for a rule, or None if not found."""
        rid = rule_id.strip().upper()
        with self._lock, self._session() as conn:
            row = conn.execute(
                """
                SELECT rv.* FROM rule_versions rv
                JOIN rule_heads rh ON rv.rule_id = rh.rule_id AND rv.version = rh.latest_version
                WHERE rv.rule_id = ?
                """,
                (rid,),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_spec(row)

    def list_active(self) -> list[CustomRuleSpec]:
        with self._lock, self._session() as conn:
            rows = conn.execute(
                """
                SELECT rv.* FROM rule_versions rv
                JOIN rule_heads rh ON rv.rule_id = rh.rule_id AND rv.version = rh.active_version
                WHERE rv.status = 'ACTIVE'
                ORDER BY rv.rule_id ASC
                """
            ).fetchall()
            return [self._row_to_spec(r) for r in rows]

    def list_all(self) -> list[CustomRuleSpec]:
        with self._lock, self._session() as conn:
            rows = conn.execute(
                """
                SELECT rv.* FROM rule_versions rv
                JOIN rule_heads rh ON rv.rule_id = rh.rule_id AND rv.version = rh.latest_version
                ORDER BY rv.rule_id ASC
                """
            ).fetchall()
            return [self._row_to_spec(r) for r in rows]

    def get_history(self, rule_id: str) -> list[dict[str, Any]]:
        rid = rule_id.strip().upper()
        with self._lock, self._session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM rule_versions
                WHERE rule_id = ?
                ORDER BY version DESC
                """,
                (rid,),
            ).fetchall()
            if not rows:
                raise KeyError(f"Rule {rid!r} not found")
            history: list[dict[str, Any]] = []
            for r in rows:
                spec = self._row_to_spec(r)
                history.append(
                    {
                        **RuleDSL.from_spec(spec).to_dict(),
                        "change_note": r["change_note"],
                        "rolled_back_from_version": r["rolled_back_from_version"],
                        "created_at": r["created_at"],
                    }
                )
            return history

    def diff_versions(self, rule_id: str, v1: int, v2: int) -> dict[str, Any]:
        spec1 = self.get_version(rule_id, v1)
        spec2 = self.get_version(rule_id, v2)
        d1 = RuleDSL.from_spec(spec1).to_dict()
        d2 = RuleDSL.from_spec(spec2).to_dict()

        changes: list[dict[str, Any]] = []
        for field_name in _DIFF_FIELDS:
            old_val = d1.get(field_name)
            new_val = d2.get(field_name)
            if old_val != new_val:
                changes.append({"field": field_name, "before": old_val, "after": new_val})

        return {
            "rule_id": rule_id.strip().upper(),
            "from_version": v1,
            "to_version": v2,
            "change_count": len(changes),
            "changes": changes,
        }
