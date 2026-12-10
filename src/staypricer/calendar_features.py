"""Calendar features of a stay night: month, weekday and public-holiday context.

A stay date means the night that starts on that date. Demand on a holiday night depends on the
next day: guests stay over when the next morning is also a day off, and book the night *before*
a holiday to start a long weekend early.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

import holidays

DayName = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
EventKind = Literal["tet", "holiday", "holiday_eve", "none"]

DAY_NAMES: tuple[DayName, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
EVENT_KINDS: tuple[EventKind, ...] = ("tet", "holiday", "holiday_eve", "none")
_TET_MARKER = "Lunar New Year"


@dataclass(frozen=True, slots=True)
class StayNight:
    stay_date: date
    month: int
    day_of_week: DayName
    event: EventKind
    event_name: str | None


class HolidayCalendar:
    """Public holidays for one country, with Vietnamese Tet detection."""

    def __init__(self, country: str = "VN") -> None:
        self.country = country
        self._by_year: dict[int, holidays.HolidayBase] = {}
        self._nights: dict[date, StayNight] = {}

    def holiday_name(self, day: date) -> str | None:
        year = self._by_year.get(day.year)
        if year is None:
            year = holidays.country_holidays(self.country, years=day.year, language="en_US")
            self._by_year[day.year] = year
        name = year.get(day)
        return str(name) if name is not None else None

    def is_day_off(self, day: date) -> bool:
        return day.weekday() >= 5 or self.holiday_name(day) is not None

    def night(self, stay_date: date) -> StayNight:
        cached = self._nights.get(stay_date)
        if cached is not None:
            return cached
        name = self.holiday_name(stay_date)
        next_day = stay_date + timedelta(days=1)
        event: EventKind = "none"
        event_name = name
        if name is not None and self.is_day_off(next_day):
            event = "tet" if _TET_MARKER in name else "holiday"
        elif name is None:
            next_name = self.holiday_name(next_day)
            if next_name is not None:
                event, event_name = "holiday_eve", f"Eve of {next_name}"
        night = StayNight(
            stay_date=stay_date,
            month=stay_date.month,
            day_of_week=DAY_NAMES[stay_date.weekday()],
            event=event,
            event_name=event_name,
        )
        self._nights[stay_date] = night
        return night
