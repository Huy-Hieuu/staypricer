from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest

from staypricer.config import PropertyConfig, UnknownRoomTypeError
from staypricer.engine import PricingEngine, PricingError, booking_pace, round_price
from staypricer.models import PricingRequest, Recommendation

HOLIDAY = date(2026, 4, 30)  # Thursday, Reunification Day, next day Labor Day
AS_OF = date(2026, 4, 20)


def request(**changes: object) -> PricingRequest:
    values: dict[str, object] = {"room_type": "standard", "stay_date": HOLIDAY, "as_of": AS_OF}
    values.update(changes)
    return PricingRequest.model_validate(values)


def assert_explains_itself(recommendation: Recommendation) -> None:
    total = sum(step.amount for step in recommendation.steps)
    assert recommendation.base_rate + total == recommendation.price
    assert recommendation.steps[-1].price_after == recommendation.price


def test_holiday_night_worked_example(engine: PricingEngine) -> None:
    # 650,000 x 1.10 (April) x 0.92 (Thursday) x 1.30 (holiday) x 0.90 (pace: nothing booked
    # while 1.8 rooms were expected) = 769,626 -> rounded to 770,000.
    recommendation = engine.recommend(request(rooms_booked=0))

    assert recommendation.price == 770_000
    assert recommendation.lead_days == 10
    assert [step.factor for step in recommendation.steps] == [
        "season",
        "weekday",
        "event",
        "occupancy",
        "pace",
        "lead_time",
        "competitor",
        "guardrails",
        "rounding",
    ]
    event = recommendation.steps[2]
    assert event.multiplier == pytest.approx(1.30)
    assert "Reunification" in event.reason
    assert recommendation.signals["event"] == "holiday"
    assert_explains_itself(recommendation)


def test_max_daily_change_caps_the_move(engine: PricingEngine) -> None:
    # Sold out on a holiday would push the price above 1,050,000, but the owner allows at most
    # +25% vs the current 650,000 in one run: 812,500 -> 810,000.
    recommendation = engine.recommend(request(rooms_booked=6, current_price=650_000))

    assert recommendation.price == 810_000
    guardrails = next(step for step in recommendation.steps if step.factor == "guardrails")
    assert "+25%" in guardrails.reason
    assert guardrails.amount < 0
    assert recommendation.change_pct == pytest.approx(24.6)
    assert_explains_itself(recommendation)


def test_rounding_never_breaks_the_daily_change_cap(engine: PricingEngine) -> None:
    # Family room: +25% vs 1,100,000 caps at 1,375,000; the nearest 10,000 (1,380,000) would
    # exceed the cap, so the price rounds down instead.
    recommendation = engine.recommend(
        request(room_type="family", rooms_booked=4, current_price=1_100_000)
    )

    assert recommendation.price == 1_370_000
    assert recommendation.change_pct == pytest.approx(24.5)
    assert_explains_itself(recommendation)


def test_floor_protects_a_quiet_night(engine: PricingEngine) -> None:
    recommendation = engine.recommend(
        request(
            stay_date=date(2026, 10, 13),
            as_of=date(2026, 10, 12),
            rooms_booked=0,
            competitor_median=300_000,
        )
    )

    assert recommendation.price == 450_000
    guardrails = next(step for step in recommendation.steps if step.factor == "guardrails")
    assert "floor" in guardrails.reason
    assert guardrails.amount > 0
    assert_explains_itself(recommendation)


def test_ceiling_limits_the_price(
    config: PropertyConfig, make_engine: Callable[[PropertyConfig], PricingEngine]
) -> None:
    rooms = [room.model_copy(update={"ceiling": 700_000}) for room in config.room_types[:1]]
    capped = make_engine(config.model_copy(update={"room_types": rooms}))

    recommendation = capped.recommend(request(rooms_booked=0))

    assert recommendation.price == 700_000
    assert_explains_itself(recommendation)


def test_competitor_detail_is_in_the_explanation(engine: PricingEngine) -> None:
    recommendation = engine.recommend(request(rooms_booked=0, competitor_median=1_000_000))
    competitor = next(step for step in recommendation.steps if step.factor == "competitor")
    assert competitor.multiplier is not None
    assert competitor.multiplier > 1
    assert "median 1,000,000" in competitor.reason
    assert_explains_itself(recommendation)


def test_stay_before_pricing_date_is_rejected(engine: PricingEngine) -> None:
    with pytest.raises(PricingError, match="before"):
        engine.recommend(request(as_of=date(2026, 5, 2)))


def test_more_rooms_booked_than_exist_is_rejected(engine: PricingEngine) -> None:
    with pytest.raises(PricingError, match="only 6"):
        engine.recommend(request(rooms_booked=7))


def test_unknown_room_type_is_rejected(engine: PricingEngine) -> None:
    with pytest.raises(UnknownRoomTypeError, match="penthouse"):
        engine.recommend(request(room_type="penthouse"))


@pytest.mark.parametrize(
    ("booked", "expected_now", "pace"),
    [(0, 0.5, 1.0), (1, 0.5, 1.0), (2, 0.5, 2.0), (3, 2.0, 1.5), (0, 2.0, 0.0), (10, 1.0, 3.0)],
)
def test_booking_pace(booked: int, expected_now: float, pace: float) -> None:
    assert booking_pace(booked, expected_now) == pytest.approx(pace)


@pytest.mark.parametrize(
    ("value", "lower", "upper", "expected"),
    [
        (774_999, 450_000, 1_500_000, 770_000),
        (775_000, 450_000, 1_500_000, 780_000),
        (451_000, 455_000, 1_500_000, 460_000),  # nearest step is below the range
        (1_499_000, 450_000, 1_495_000, 1_490_000),  # nearest step is above the range
        (452_000, 451_000, 455_000, 452_000),  # no step fits: keep the exact price
    ],
)
def test_round_price(value: float, lower: int, upper: int, expected: int) -> None:
    assert round_price(value, 10_000, lower, upper) == expected
