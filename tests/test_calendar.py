from __future__ import annotations

from datetime import date

import pytest

from staypricer.calendar_features import HolidayCalendar


@pytest.fixture(scope="module")
def calendar() -> HolidayCalendar:
    return HolidayCalendar("VN")


def test_ordinary_weeknight(calendar: HolidayCalendar) -> None:
    night = calendar.night(date(2026, 3, 11))
    assert (night.month, night.day_of_week, night.event, night.event_name) == (
        3,
        "wed",
        "none",
        None,
    )


def test_reunification_day_is_a_holiday_night(calendar: HolidayCalendar) -> None:
    night = calendar.night(date(2026, 4, 30))
    assert night.event == "holiday"
    assert night.event_name is not None
    assert "Reunification" in night.event_name


def test_night_before_a_holiday(calendar: HolidayCalendar) -> None:
    night = calendar.night(date(2026, 4, 29))
    assert night.event == "holiday_eve"
    assert night.event_name is not None
    assert night.event_name.startswith("Eve of ")


def test_labor_day_followed_by_a_weekend_stays_a_holiday_night(calendar: HolidayCalendar) -> None:
    assert calendar.night(date(2026, 5, 1)).event == "holiday"  # Friday, next day is Saturday


def test_tet_is_detected(calendar: HolidayCalendar) -> None:
    night = calendar.night(date(2026, 2, 17))  # first day of the Lunar New Year 2026
    assert night.event == "tet"
    assert night.event_name is not None
    assert "Lunar New Year" in night.event_name


def test_weekends_are_days_off(calendar: HolidayCalendar) -> None:
    assert calendar.is_day_off(date(2026, 3, 14))  # Saturday
    assert not calendar.is_day_off(date(2026, 3, 11))  # Wednesday
