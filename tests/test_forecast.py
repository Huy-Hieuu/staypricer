from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from staypricer.calendar_features import HolidayCalendar
from staypricer.config import PropertyConfig
from staypricer.engine import build_forecaster
from staypricer.forecast import BookingRecord, SeasonalBaselineForecaster, load_bookings_csv

MONDAY = date(2026, 3, 2)
SATURDAY = date(2026, 3, 7)


@pytest.fixture(scope="module")
def calendar() -> HolidayCalendar:
    return HolidayCalendar("VN")


@pytest.fixture
def small_history(calendar: HolidayCalendar) -> SeasonalBaselineForecaster:
    bookings = [
        BookingRecord(MONDAY, "standard", lead_days=10, price=600_000),
        BookingRecord(MONDAY, "standard", lead_days=3, price=600_000),
        BookingRecord(SATURDAY, "standard", lead_days=0, price=700_000),
    ]
    return SeasonalBaselineForecaster.fit(
        bookings,
        start=MONDAY,
        end=date(2026, 3, 8),
        capacity={"standard": 2},
        calendar=calendar,
    )


def test_occupancy_by_month_and_weekday(small_history: SeasonalBaselineForecaster) -> None:
    assert small_history.expected_occupancy("standard", date(2026, 3, 9)) == 1.0  # a Monday
    assert small_history.expected_occupancy("standard", date(2026, 3, 14)) == 0.5  # a Saturday


def test_unseen_slot_falls_back_to_room_average(small_history: SeasonalBaselineForecaster) -> None:
    unseen = small_history.expected_occupancy("standard", date(2026, 7, 6))
    assert unseen == pytest.approx(1.5 / 7)
    assert small_history.expected_occupancy("family", date(2026, 7, 6)) == 0.5


def test_booking_curve(small_history: SeasonalBaselineForecaster) -> None:
    assert small_history.booked_share(-1) == 1.0
    assert small_history.booked_share(0) == pytest.approx(2 / 3)
    assert small_history.booked_share(3) == pytest.approx(1 / 3)
    assert small_history.booked_share(10) == 0.0
    assert small_history.booked_share(400) == 0.0


def test_synthetic_history_learns_seasonality(
    config: PropertyConfig, calendar: HolidayCalendar
) -> None:
    forecaster = build_forecaster(config, calendar)
    summer_saturday = forecaster.expected_occupancy("standard", date(2026, 7, 11))
    rainy_tuesday = forecaster.expected_occupancy("standard", date(2026, 10, 13))
    assert summer_saturday > rainy_tuesday
    shares = [forecaster.booked_share(lead) for lead in (60, 30, 7, 1, 0)]
    assert shares == sorted(shares)


def test_forecast_from_a_bookings_csv(
    tmp_path: Path, config: PropertyConfig, calendar: HolidayCalendar
) -> None:
    path = tmp_path / "bookings.csv"
    path.write_text(
        "stay_date,room_type,lead_days,price\n"
        "2026-03-02,standard,10,600000\n"
        "2026-03-07,standard,0,700000\n",
        encoding="utf-8",
    )
    assert load_bookings_csv(path)[1] == BookingRecord(SATURDAY, "standard", 0, 700_000)

    forecaster = build_forecaster(config, calendar, history_file=path)

    assert forecaster.expected_occupancy("standard", date(2026, 3, 9)) == pytest.approx(1 / 6)
