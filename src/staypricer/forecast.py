"""Demand forecasting behind a small interface, so a stronger model can replace the baseline.

The pricing engine only needs two answers from a forecaster:

* how full a room type is expected to be on a stay night, and
* what share of the final bookings is usually on the books a given number of days out.

Together they give the *booking pace*: are we ahead of or behind a normal year?
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from statistics import fmean
from typing import Protocol, Self

from staypricer.calendar_features import HolidayCalendar

MAX_LEAD_DAYS = 365


@dataclass(frozen=True, slots=True)
class BookingRecord:
    """One room-night sold: which night, which room type, how many days ahead, at what price."""

    stay_date: date
    room_type: str
    lead_days: int
    price: int


class DemandForecaster(Protocol):
    def expected_occupancy(self, room_type: str, stay_date: date) -> float:
        """Expected final share of rooms sold for the night, between 0 and 1."""
        ...

    def booked_share(self, lead_days: int) -> float:
        """Share of the final bookings usually already made `lead_days` before arrival."""
        ...


class SeasonalBaselineForecaster:
    """Seasonality and weekday baseline learned from a booking history.

    * Normal nights: mean occupancy by room type, month and weekday.
    * Holiday nights (Tet, public holidays and their eves): mean occupancy by holiday kind.
    * Booking curve: share of bookings made more than N days before arrival.
    """

    def __init__(
        self,
        *,
        calendar: HolidayCalendar,
        by_slot: Mapping[tuple[str, int, int], float],
        by_event: Mapping[tuple[str, str], float],
        by_room: Mapping[str, float],
        curve: list[float],
    ) -> None:
        self._calendar = calendar
        self._by_slot = dict(by_slot)
        self._by_event = dict(by_event)
        self._by_room = dict(by_room)
        self._curve = curve

    @classmethod
    def fit(
        cls,
        bookings: Iterable[BookingRecord],
        *,
        start: date,
        end: date,
        capacity: Mapping[str, int],
        calendar: HolidayCalendar,
    ) -> Self:
        """Fit on bookings for stay nights from `start` to `end` (inclusive)."""
        if end < start:
            raise ValueError("history end must not be before its start")
        records = list(bookings)
        sold = Counter((record.room_type, record.stay_date) for record in records)
        slots: dict[tuple[str, int, int], list[float]] = defaultdict(list)
        events: dict[tuple[str, str], list[float]] = defaultdict(list)
        rooms: dict[str, list[float]] = defaultdict(list)
        day = start
        while day <= end:
            night = calendar.night(day)
            for room_type, rooms_available in capacity.items():
                occupancy = min(sold[(room_type, day)], rooms_available) / rooms_available
                rooms[room_type].append(occupancy)
                if night.event == "none":
                    slots[(room_type, day.month, day.weekday())].append(occupancy)
                else:
                    events[(room_type, night.event)].append(occupancy)
            day += timedelta(days=1)

        lead_counts = Counter(min(max(record.lead_days, 0), MAX_LEAD_DAYS) for record in records)
        total = len(records)
        curve: list[float] = []
        made_later = 0  # bookings made at most `lead` days before arrival
        for lead in range(MAX_LEAD_DAYS + 1):
            made_later += lead_counts[lead]
            curve.append((total - made_later) / total if total else 0.0)

        return cls(
            calendar=calendar,
            by_slot={key: fmean(values) for key, values in slots.items()},
            by_event={key: fmean(values) for key, values in events.items()},
            by_room={key: fmean(values) for key, values in rooms.items()},
            curve=curve,
        )

    def expected_occupancy(self, room_type: str, stay_date: date) -> float:
        night = self._calendar.night(stay_date)
        if night.event != "none" and (room_type, night.event) in self._by_event:
            return self._by_event[(room_type, night.event)]
        slot = (room_type, stay_date.month, stay_date.weekday())
        if slot in self._by_slot:
            return self._by_slot[slot]
        return self._by_room.get(room_type, 0.5)

    def booked_share(self, lead_days: int) -> float:
        if lead_days < 0:
            return 1.0
        return self._curve[min(lead_days, MAX_LEAD_DAYS)]


def load_bookings_csv(path: str | Path) -> list[BookingRecord]:
    """Read past bookings from a CSV with columns stay_date, room_type, lead_days, price."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return [
            BookingRecord(
                stay_date=date.fromisoformat(row["stay_date"]),
                room_type=row["room_type"],
                lead_days=int(row["lead_days"]),
                price=int(row["price"]),
            )
            for row in csv.DictReader(handle)
        ]
