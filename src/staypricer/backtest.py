"""Backtest: replay a year of synthetic demand under static vs dynamic pricing.

1. Simulate the year *before* the test period with the owner's static price. That is the
   booking history an owner would have, and the forecast learns from it.
2. Replay the test period twice against the same guests: once with the static price, once
   with the pricing engine repricing each night at every booking window (auto-applied).
3. Compare revenue, ADR, occupancy and RevPAR.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any

from staypricer.calendar_features import HolidayCalendar
from staypricer.config import PropertyConfig, RoomType
from staypricer.engine import PricingEngine
from staypricer.forecast import SeasonalBaselineForecaster
from staypricer.models import PricingRequest
from staypricer.rule_engine import PricingRules
from staypricer.synthetic import SimulationResult, StaticPolicy, SyntheticMarket, simulate

MonthKey = tuple[int, int]


class DynamicPolicy:
    """The pricing engine with every recommendation auto-applied."""

    name = "dynamic"

    def __init__(self, engine: PricingEngine) -> None:
        self.engine = engine

    def price(
        self,
        room: RoomType,
        stay_date: date,
        as_of: date,
        rooms_booked: int,
        competitor_median: int,
        current_price: int | None,
    ) -> int:
        request = PricingRequest(
            room_type=room.id,
            stay_date=stay_date,
            as_of=as_of,
            rooms_booked=rooms_booked,
            competitor_median=competitor_median,
            current_price=current_price,
        )
        return self.engine.recommend(request).price


@dataclass(frozen=True, slots=True)
class Performance:
    revenue: int
    room_nights_sold: int
    room_nights_available: int

    @property
    def occupancy(self) -> float:
        return self.room_nights_sold / self.room_nights_available

    @property
    def adr(self) -> float:
        """Average daily rate: revenue per room-night sold."""
        return self.revenue / self.room_nights_sold if self.room_nights_sold else 0.0

    @property
    def revpar(self) -> float:
        """Revenue per available room-night."""
        return self.revenue / self.room_nights_available

    def to_dict(self) -> dict[str, float | int]:
        return {
            **asdict(self),
            "occupancy": round(self.occupancy, 4),
            "adr": round(self.adr),
            "revpar": round(self.revpar),
        }


@dataclass(frozen=True, slots=True)
class MonthResult:
    month: str
    static_revenue: int
    dynamic_revenue: int
    static_occupancy: float
    dynamic_occupancy: float


@dataclass(frozen=True, slots=True)
class BacktestReport:
    property_name: str
    currency: str
    start: date
    end: date
    rooms: int
    rules_version: str
    static: Performance
    dynamic: Performance
    months: tuple[MonthResult, ...]

    def change_pct(self, metric: str) -> float:
        before = float(getattr(self.static, metric))
        after = float(getattr(self.dynamic, metric))
        return (after - before) / before * 100 if before else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "property": self.property_name,
            "currency": self.currency,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "rooms": self.rooms,
            "rules_version": self.rules_version,
            "static": self.static.to_dict(),
            "dynamic": self.dynamic.to_dict(),
            "change_pct": {
                metric: round(self.change_pct(metric), 1)
                for metric in ("revenue", "adr", "occupancy", "revpar")
            },
            "months": [asdict(month) for month in self.months],
        }


def summarize(result: SimulationResult) -> Performance:
    return Performance(
        revenue=sum(booking.price for booking in result.bookings),
        room_nights_sold=len(result.bookings),
        room_nights_available=result.rooms_available,
    )


def run_backtest(config: PropertyConfig, start: date, end: date, seed: int = 7) -> BacktestReport:
    if end < start:
        raise ValueError("backtest end must not be before its start")
    calendar = HolidayCalendar(config.property.country)
    market = SyntheticMarket(config, calendar, seed)

    history_start, history_end = start - timedelta(days=365), start - timedelta(days=1)
    history = simulate(market, StaticPolicy(), history_start, history_end)
    forecaster = SeasonalBaselineForecaster.fit(
        history.bookings,
        start=history_start,
        end=history_end,
        capacity={room.id: room.rooms for room in config.room_types},
        calendar=calendar,
    )
    rules = PricingRules.load(config.pricing.rules_file)
    engine = PricingEngine(config, rules, forecaster, calendar)

    static = simulate(market, StaticPolicy(), start, end)
    dynamic = simulate(market, DynamicPolicy(engine), start, end)
    return BacktestReport(
        property_name=config.property.name,
        currency=config.property.currency,
        start=start,
        end=end,
        rooms=config.total_rooms(),
        rules_version=rules.version,
        static=summarize(static),
        dynamic=summarize(dynamic),
        months=_by_month(static, dynamic, config.total_rooms()),
    )


def _by_month(
    static: SimulationResult, dynamic: SimulationResult, rooms: int
) -> tuple[MonthResult, ...]:
    nights: dict[MonthKey, int] = defaultdict(int)
    day = static.start
    while day <= static.end:
        nights[(day.year, day.month)] += 1
        day += timedelta(days=1)

    def totals(result: SimulationResult) -> tuple[dict[MonthKey, int], dict[MonthKey, int]]:
        revenue: dict[MonthKey, int] = defaultdict(int)
        sold: dict[tuple[int, int], int] = defaultdict(int)
        for booking in result.bookings:
            key = (booking.stay_date.year, booking.stay_date.month)
            revenue[key] += booking.price
            sold[key] += 1
        return revenue, sold

    static_revenue, static_sold = totals(static)
    dynamic_revenue, dynamic_sold = totals(dynamic)
    return tuple(
        MonthResult(
            month=date(year, month, 1).strftime("%b %Y"),
            static_revenue=static_revenue[(year, month)],
            dynamic_revenue=dynamic_revenue[(year, month)],
            static_occupancy=round(static_sold[(year, month)] / (count * rooms), 4),
            dynamic_occupancy=round(dynamic_sold[(year, month)] / (count * rooms), 4),
        )
        for (year, month), count in sorted(nights.items())
    )
