from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from staypricer.approval import (
    DecisionError,
    DecisionStatus,
    DecisionStore,
    RecommendationNotFoundError,
    initial_status,
)
from staypricer.engine import PricingEngine
from staypricer.models import PricingRequest, Recommendation

BAND = 0.10


def recommend(engine: PricingEngine, current_price: int | None) -> Recommendation:
    """The worked holiday example: recommends 770,000."""
    return engine.recommend(
        PricingRequest(
            room_type="standard",
            stay_date=date(2026, 4, 30),
            as_of=date(2026, 4, 20),
            current_price=current_price,
        )
    )


@pytest.fixture
def store() -> Iterator[DecisionStore]:
    with DecisionStore() as store:
        yield store


@pytest.mark.parametrize(
    ("current", "band", "status"),
    [
        (None, BAND, DecisionStatus.PENDING),  # nothing to compare with
        (720_000, BAND, DecisionStatus.AUTO_APPLIED),  # +6.9%
        (700_000, BAND, DecisionStatus.AUTO_APPLIED),  # exactly +10%
        (650_000, BAND, DecisionStatus.PENDING),  # +18.5%
        (720_000, 0.0, DecisionStatus.PENDING),  # auto-apply switched off
    ],
)
def test_initial_status(
    engine: PricingEngine, current: int | None, band: float, status: DecisionStatus
) -> None:
    assert initial_status(recommend(engine, current), band) is status


def test_small_change_is_auto_applied(engine: PricingEngine, store: DecisionStore) -> None:
    recorded = store.record(recommend(engine, 720_000), BAND)
    assert recorded.status is DecisionStatus.AUTO_APPLIED
    assert recorded.final_price == 770_000
    assert recorded.decided_by == "auto"


def test_owner_approves_a_pending_recommendation(
    engine: PricingEngine, store: DecisionStore
) -> None:
    recorded = store.record(recommend(engine, 650_000), BAND)
    assert recorded.status is DecisionStatus.PENDING
    assert recorded.final_price is None

    approved = store.approve(recorded.id, note="holiday, fine")

    assert approved.status is DecisionStatus.APPROVED
    assert approved.final_price == 770_000
    assert approved.decided_by == "owner"
    assert approved.note == "holiday, fine"
    assert approved.decided_at is not None
    with pytest.raises(DecisionError, match="already approved"):
        store.approve(recorded.id)


def test_owner_overrides_with_own_price(engine: PricingEngine, store: DecisionStore) -> None:
    recorded = store.record(recommend(engine, 650_000), BAND)
    overridden = store.override(recorded.id, 720_000, note="regular guests")
    assert overridden.status is DecisionStatus.OVERRIDDEN
    assert overridden.final_price == 720_000
    assert overridden.recommendation.price == 770_000  # the original advice is kept


def test_owner_can_override_an_auto_applied_price(
    engine: PricingEngine, store: DecisionStore
) -> None:
    recorded = store.record(recommend(engine, 720_000), BAND)
    assert store.override(recorded.id, 740_000).final_price == 740_000


def test_reject_keeps_the_current_price(engine: PricingEngine, store: DecisionStore) -> None:
    recorded = store.record(recommend(engine, 650_000), BAND)
    rejected = store.reject(recorded.id)
    assert rejected.status is DecisionStatus.REJECTED
    assert rejected.final_price == 650_000
    with pytest.raises(DecisionError):
        store.override(recorded.id, 700_000)


def test_invalid_decisions(engine: PricingEngine, store: DecisionStore) -> None:
    recorded = store.record(recommend(engine, 720_000), BAND)
    with pytest.raises(DecisionError):
        store.approve(recorded.id)  # already auto-applied
    with pytest.raises(DecisionError, match="positive"):
        store.override(recorded.id, 0)
    with pytest.raises(RecommendationNotFoundError):
        store.approve(999)


def test_find_by_status_and_persistence(engine: PricingEngine, tmp_path: Path) -> None:
    path = tmp_path / "decisions" / "staypricer.db"
    with DecisionStore(path) as store:
        store.record(recommend(engine, 720_000), BAND)
        pending = store.record(recommend(engine, 650_000), BAND)

    with DecisionStore(path) as reopened:
        assert [item.id for item in reopened.find(DecisionStatus.PENDING)] == [pending.id]
        assert len(reopened.find()) == 2
        assert reopened.get(pending.id).recommendation == pending.recommendation
