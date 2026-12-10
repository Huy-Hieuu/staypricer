"""A synthetic booking market for the fictional Seaside Homestay.

The market is a small, explicit model of how guests book a beach homestay near a big city:

* Each stay night gets a number of booking requests (Poisson). The expected count follows the
  season, the weekday and public holidays, with day-to-day noise.
* Requests arrive across a 60-day booking window. Holiday nights are booked earlier.
* Every request has a willingness to pay drawn around the local market price (the competitor
  median for that night). A guest books if the price on offer is at or below it and a room is
  free.

Requests are generated from a fixed seed per stay night, so every pricing policy faces exactly
the same guests (common random numbers). That makes before/after revenue comparisons fair.
All numbers are made up; no real property or guest data is involved.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Protocol

from staypricer.calendar_features import HolidayCalendar
from staypricer.config import PropertyConfig, RoomType
from staypricer.forecast import BookingRecord
from staypricer.models import PricingRequest

# Booking windows as (min lead days, max lead days); the price is reset at the start of each.
BOOKING_WINDOWS: tuple[tuple[int, int], ...] = ((31, 60), (15, 30), (8, 14), (4, 7), (2, 3), (0, 1))
_SHARE_NORMAL = (0.07, 0.12, 0.17, 0.22, 0.18, 0.24)
_SHARE_HOLIDAY = (0.18, 0.25, 0.22, 0.17, 0.10, 0.08)

# Ground truth of the synthetic world. The pricing rules do not read these numbers; they only
# see the signals an owner could observe (calendar, bookings so far, competitor prices).
# Monthly tuples run January to December; weekday tuples run Monday to Sunday.
_DEMAND_BY_MONTH = (1.15, 1.15, 1.05, 1.10, 0.95, 1.30, 1.35, 1.25, 0.75, 0.70, 0.75, 1.05)
_DEMAND_BY_WEEKDAY = (0.75, 0.70, 0.75, 0.85, 1.45, 1.75, 0.70)
_DEMAND_BY_EVENT = {"tet": 2.0, "holiday": 2.4, "holiday_eve": 1.8, "none": 1.0}
_PRICE_BY_MONTH = (1.10, 1.10, 1.00, 1.05, 0.95, 1.15, 1.20, 1.15, 0.85, 0.80, 0.85, 1.00)
_PRICE_BY_WEEKDAY = (0.93, 0.92, 0.93, 0.95, 1.12, 1.25, 0.92)
_PRICE_BY_EVENT = {"tet": 1.35, "holiday": 1.40, "holiday_eve": 1.20, "none": 1.0}

REQUESTS_PER_ROOM = 1.4  # expected requests per room on an average night
DEMAND_NOISE = 0.25  # log-normal sigma of night-to-night demand swings
PRICE_NOISE = 0.06  # log-normal sigma of the competitor median around its pattern
WTP_SPREAD = 0.35  # log-normal sigma of guests' willingness to pay


@dataclass(frozen=True, slots=True)
class BookingRequest:
    stay_date: date
    room_type: str
    lead_days: int
    willingness_to_pay: float


class PricingPolicy(Protocol):
    """Anything that can set a nightly price from what an owner sees on a given day."""

    name: str

    def price(
        self,
        room: RoomType,
        stay_date: date,
        as_of: date,
        rooms_booked: int,
        competitor_median: int,
        current_price: int | None,
    ) -> int: ...


class StaticPolicy:
    """The usual small-property baseline: one price all year."""

    name = "static"

    def price(
        self,
        room: RoomType,
        stay_date: date,
        as_of: date,
        rooms_booked: int,
        competitor_median: int,
        current_price: int | None,
    ) -> int:
        return room.base_rate


@dataclass(slots=True)
class SimulationResult:
    policy: str
    start: date
    end: date
    rooms_available: int
    bookings: list[BookingRecord] = field(default_factory=list)


class SyntheticMarket:
    def __init__(
        self, config: PropertyConfig, calendar: HolidayCalendar | None = None, seed: int = 7
    ) -> None:
        self.config = config
        self.calendar = calendar or HolidayCalendar(config.property.country)
        self.seed = seed

    def competitor_median(self, room: RoomType, stay_date: date) -> int:
        """Median price of comparable properties for the night (also guests' reference price)."""
        night = self.calendar.night(stay_date)
        rng = random.Random(f"{self.seed}:price:{room.id}:{stay_date.isoformat()}")
        level = (
            _PRICE_BY_MONTH[night.month - 1]
            * _PRICE_BY_WEEKDAY[stay_date.weekday()]
            * _PRICE_BY_EVENT[night.event]
            * rng.lognormvariate(0.0, PRICE_NOISE)
        )
        return int(round(room.base_rate * level, -4))

    def requests(self, room: RoomType, stay_date: date) -> list[BookingRequest]:
        """All booking requests for one room type and night, earliest first."""
        night = self.calendar.night(stay_date)
        rng = random.Random(f"{self.seed}:demand:{room.id}:{stay_date.isoformat()}")
        expected = (
            room.rooms
            * REQUESTS_PER_ROOM
            * _DEMAND_BY_MONTH[night.month - 1]
            * _DEMAND_BY_WEEKDAY[stay_date.weekday()]
            * _DEMAND_BY_EVENT[night.event]
            * rng.lognormvariate(0.0, DEMAND_NOISE)
        )
        shares = _SHARE_NORMAL if night.event == "none" else _SHARE_HOLIDAY
        reference = self.competitor_median(room, stay_date)
        requests: list[BookingRequest] = []
        for (low, high), share in zip(BOOKING_WINDOWS, shares, strict=True):
            for _ in range(_poisson(rng, expected * share)):
                requests.append(
                    BookingRequest(
                        stay_date=stay_date,
                        room_type=room.id,
                        lead_days=rng.randint(low, high),
                        willingness_to_pay=reference * rng.lognormvariate(0.0, WTP_SPREAD),
                    )
                )
        requests.sort(key=lambda request: -request.lead_days)
        return requests

    def rooms_booked(self, room: RoomType, stay_date: date, as_of: date, price: int) -> int:
        """Rooms sold for a night by `as_of` if the owner had kept a fixed `price`."""
        lead_now = (stay_date - as_of).days
        booked = 0
        for request in self.requests(room, stay_date):
            if request.lead_days <= lead_now or booked >= room.rooms:
                break
            if request.willingness_to_pay >= price:
                booked += 1
        return booked

    def pricing_request(self, room: RoomType, stay_date: date, as_of: date) -> PricingRequest:
        """What the owner sees on `as_of` after selling at the base rate so far."""
        return PricingRequest(
            room_type=room.id,
            stay_date=stay_date,
            as_of=as_of,
            rooms_booked=self.rooms_booked(room, stay_date, as_of, room.base_rate),
            competitor_median=self.competitor_median(room, stay_date),
            current_price=room.base_rate,
        )


def simulate(
    market: SyntheticMarket, policy: PricingPolicy, start: date, end: date
) -> SimulationResult:
    """Sell every night from `start` to `end` with `policy`, repricing at each booking window."""
    nights = (end - start).days + 1
    result = SimulationResult(
        policy=policy.name,
        start=start,
        end=end,
        rooms_available=nights * market.config.total_rooms(),
    )
    for stay_date in _days(start, end):
        for room in market.config.room_types:
            requests = market.requests(room, stay_date)
            competitor = market.competitor_median(room, stay_date)
            booked = 0
            price: int | None = None
            for low, high in BOOKING_WINDOWS:
                price = policy.price(
                    room,
                    stay_date,
                    stay_date - timedelta(days=high),
                    booked,
                    competitor,
                    price,
                )
                for request in requests:
                    if not low <= request.lead_days <= high or booked >= room.rooms:
                        continue
                    if request.willingness_to_pay >= price:
                        booked += 1
                        result.bookings.append(
                            BookingRecord(stay_date, room.id, request.lead_days, price)
                        )
    return result


def _days(start: date, end: date) -> Iterator[date]:
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def _poisson(rng: random.Random, mean: float) -> int:
    """Knuth's method; fine for the small means of a homestay."""
    if mean <= 0:
        return 0
    limit = math.exp(-mean)
    count, product = 0, rng.random()
    while product > limit:
        count += 1
        product *= rng.random()
    return count
