"""Owner approval flow: auto-apply small moves, queue the rest, and record every decision."""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel

from staypricer.models import Recommendation


class DecisionStatus(StrEnum):
    PENDING = "pending"
    AUTO_APPLIED = "auto_applied"
    APPROVED = "approved"
    OVERRIDDEN = "overridden"
    REJECTED = "rejected"


class DecisionError(RuntimeError):
    """The decision is not allowed in the recommendation's current state."""


class RecommendationNotFoundError(LookupError):
    pass


class RecordedRecommendation(BaseModel):
    id: int
    status: DecisionStatus
    final_price: int | None
    created_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    note: str | None
    recommendation: Recommendation


def initial_status(recommendation: Recommendation, auto_apply_band: float) -> DecisionStatus:
    """Auto-apply when the move vs the current price stays inside the band; else ask the owner.

    A night without a current price always goes to the owner: there is nothing to compare with.
    """
    current = recommendation.current_price
    if auto_apply_band <= 0 or current is None:
        return DecisionStatus.PENDING
    if abs(recommendation.price - current) <= auto_apply_band * current:
        return DecisionStatus.AUTO_APPLIED
    return DecisionStatus.PENDING


_SCHEMA = """
CREATE TABLE IF NOT EXISTS recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id TEXT NOT NULL,
    room_type TEXT NOT NULL,
    stay_date TEXT NOT NULL,
    recommended_price INTEGER NOT NULL,
    current_price INTEGER,
    rules_version TEXT NOT NULL,
    status TEXT NOT NULL,
    final_price INTEGER,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    note TEXT,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS recommendations_status ON recommendations (status);
"""


class DecisionStore:
    """SQLite log of recommendations and the owner's decisions on them."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def record(
        self, recommendation: Recommendation, auto_apply_band: float
    ) -> RecordedRecommendation:
        status = initial_status(recommendation, auto_apply_band)
        now = _now()
        final_price = recommendation.price if status is DecisionStatus.AUTO_APPLIED else None
        decided_at, decided_by = (now, "auto") if final_price is not None else (None, None)
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO recommendations (property_id, room_type, stay_date,"
                " recommended_price, current_price, rules_version, status, final_price,"
                " created_at, decided_at, decided_by, payload)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    recommendation.property_id,
                    recommendation.room_type,
                    recommendation.stay_date.isoformat(),
                    recommendation.price,
                    recommendation.current_price,
                    recommendation.rules_version,
                    status.value,
                    final_price,
                    now.isoformat(),
                    decided_at.isoformat() if decided_at else None,
                    decided_by,
                    recommendation.model_dump_json(),
                ),
            )
            row_id = cursor.lastrowid
        assert row_id is not None
        return self.get(row_id)

    def get(self, recommendation_id: int) -> RecordedRecommendation:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM recommendations WHERE id = ?", (recommendation_id,)
            ).fetchone()
        if row is None:
            raise RecommendationNotFoundError(f"no recommendation with id {recommendation_id}")
        return _from_row(row)

    def find(
        self, status: DecisionStatus | None = None, limit: int = 100
    ) -> list[RecordedRecommendation]:
        query = "SELECT * FROM recommendations"
        params: tuple[object, ...] = ()
        if status is not None:
            query += " WHERE status = ?"
            params = (status.value,)
        query += " ORDER BY stay_date, room_type, id LIMIT ?"
        with self._lock:
            rows = self._db.execute(query, (*params, limit)).fetchall()
        return [_from_row(row) for row in rows]

    def approve(
        self, recommendation_id: int, by: str = "owner", note: str | None = None
    ) -> RecordedRecommendation:
        current = self.get(recommendation_id)
        self._require(current, {DecisionStatus.PENDING}, "approve")
        return self._decide(
            current, DecisionStatus.APPROVED, current.recommendation.price, by, note
        )

    def override(
        self, recommendation_id: int, price: int, by: str = "owner", note: str | None = None
    ) -> RecordedRecommendation:
        if price <= 0:
            raise DecisionError("override price must be positive")
        current = self.get(recommendation_id)
        self._require(current, {DecisionStatus.PENDING, DecisionStatus.AUTO_APPLIED}, "override")
        return self._decide(current, DecisionStatus.OVERRIDDEN, price, by, note)

    def reject(
        self, recommendation_id: int, by: str = "owner", note: str | None = None
    ) -> RecordedRecommendation:
        current = self.get(recommendation_id)
        self._require(current, {DecisionStatus.PENDING}, "reject")
        return self._decide(
            current, DecisionStatus.REJECTED, current.recommendation.current_price, by, note
        )

    @staticmethod
    def _require(
        current: RecordedRecommendation, allowed: set[DecisionStatus], action: str
    ) -> None:
        if current.status not in allowed:
            raise DecisionError(
                f"cannot {action} recommendation {current.id}: it is already {current.status.value}"
            )

    def _decide(
        self,
        current: RecordedRecommendation,
        status: DecisionStatus,
        final_price: int | None,
        by: str,
        note: str | None,
    ) -> RecordedRecommendation:
        with self._lock, self._db:
            updated = self._db.execute(
                "UPDATE recommendations SET status = ?, final_price = ?, decided_at = ?,"
                " decided_by = ?, note = ? WHERE id = ? AND status = ?",
                (
                    status.value,
                    final_price,
                    _now().isoformat(),
                    by,
                    note,
                    current.id,
                    current.status.value,
                ),
            ).rowcount
        if updated != 1:
            raise DecisionError(f"recommendation {current.id} changed while deciding; retry")
        return self.get(current.id)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _from_row(row: sqlite3.Row) -> RecordedRecommendation:
    return RecordedRecommendation(
        id=row["id"],
        status=DecisionStatus(row["status"]),
        final_price=row["final_price"],
        created_at=datetime.fromisoformat(row["created_at"]),
        decided_at=datetime.fromisoformat(row["decided_at"]) if row["decided_at"] else None,
        decided_by=row["decided_by"],
        note=row["note"],
        recommendation=Recommendation.model_validate_json(row["payload"]),
    )
