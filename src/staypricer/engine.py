"""The pricing pipeline: base rate -> demand factors -> owner guardrails -> rounding.

Every step is recorded as a `PriceStep`, so the recommendation explains itself: the amounts of
all steps add up exactly to the difference between the final price and the base rate.
"""

from __future__ import annotations

import math
from calendar import day_name, month_name
from datetime import date
from pathlib import Path
from typing import Any

from staypricer.calendar_features import HolidayCalendar, StayNight
from staypricer.config import PropertyConfig, RoomType
from staypricer.forecast import (
    DemandForecaster,
    SeasonalBaselineForecaster,
    load_bookings_csv,
)
from staypricer.models import PriceStep, PricingRequest, Recommendation
from staypricer.rule_engine import FactorResult, PricingRules
from staypricer.synthetic import StaticPolicy, SyntheticMarket, simulate

# The bundled sample property learns its forecast from a synthetic year of static-price sales.
SAMPLE_HISTORY_START = date(2025, 1, 1)
SAMPLE_HISTORY_END = date(2025, 12, 31)


class PricingError(ValueError):
    """The request cannot be priced (for example, a stay date before the pricing date)."""


def booking_pace(rooms_booked: int, expected_rooms_now: float) -> float:
    """Rooms on the books vs the rooms a normal year would have by now.

    With fewer than one room of expected pickup there is not enough signal yet, so the pace is
    neutral unless at least two rooms are already sold.
    """
    if expected_rooms_now < 1.0 and rooms_booked <= 1:
        return 1.0
    return round(min(rooms_booked / max(expected_rooms_now, 1.0), 3.0), 3)


def round_price(value: float, step: int, lower: float, upper: float) -> int:
    """Round to the nearest `step` without leaving the allowed range [lower, upper].

    If no multiple of `step` fits in the range, the price is kept unrounded.
    """
    rounded = math.floor(value / step + 0.5) * step
    if rounded < lower:
        rounded = math.ceil(lower / step) * step
    if rounded > upper:
        rounded = math.floor(upper / step) * step
    if not lower <= rounded <= upper:
        return round(value)
    return int(rounded)


class PricingEngine:
    def __init__(
        self,
        config: PropertyConfig,
        rules: PricingRules,
        forecaster: DemandForecaster,
        calendar: HolidayCalendar,
    ) -> None:
        self.config = config
        self.rules = rules
        self.forecaster = forecaster
        self.calendar = calendar

    def recommend(self, request: PricingRequest) -> Recommendation:
        room = self.config.room_type(request.room_type)
        as_of = request.as_of or date.today()
        lead_days = (request.stay_date - as_of).days
        if lead_days < 0:
            raise PricingError(f"stay date {request.stay_date} is before as-of date {as_of}")
        if request.rooms_booked > room.rooms:
            raise PricingError(
                f"{request.rooms_booked} rooms booked but {room.id!r} has only {room.rooms}"
            )

        night = self.calendar.night(request.stay_date)
        occupancy = request.rooms_booked / room.rooms
        expected_final = self.forecaster.expected_occupancy(room.id, request.stay_date)
        expected_now = expected_final * self.forecaster.booked_share(lead_days) * room.rooms
        pace = booking_pace(request.rooms_booked, expected_now)
        context: dict[str, Any] = {
            "base_rate": room.base_rate,
            "month": night.month,
            "day_of_week": night.day_of_week,
            "event": night.event,
            "occupancy": occupancy,
            "pace": pace,
            "lead_days": lead_days,
            "has_competitor": request.competitor_median is not None,
            "competitor_median": request.competitor_median or 0,
        }
        outcome = self.rules.evaluate(context)

        steps: list[PriceStep] = []
        running = float(room.base_rate)
        shown = room.base_rate
        for factor in outcome.factors:
            running_before = running
            running *= factor.multiplier
            after = round(running)
            detail = self._detail(
                factor, night, request, room, lead_days, expected_now, running_before
            )
            steps.append(
                PriceStep(
                    factor=factor.name,
                    label=factor.label,
                    multiplier=round(factor.multiplier, 4),
                    amount=after - shown,
                    price_after=after,
                    reason=f"{factor.reason} ({detail})" if detail else factor.reason,
                )
            )
            shown = after

        lower, upper = price_limits(room, request.current_price)
        guarded, note = _clamp(running, room, request.current_price, lower, upper)
        guarded_shown = round(guarded)
        steps.append(
            PriceStep(
                factor="guardrails",
                label="Owner limits",
                multiplier=None,
                amount=guarded_shown - shown,
                price_after=guarded_shown,
                reason=note,
            )
        )
        price = round_price(guarded, self.config.pricing.round_to, lower, upper)
        steps.append(
            PriceStep(
                factor="rounding",
                label="Rounding",
                multiplier=None,
                amount=price - guarded_shown,
                price_after=price,
                reason=f"Rounded to the nearest {self.config.pricing.round_to:,}",
            )
        )

        change_pct = None
        if request.current_price is not None:
            change_pct = round((price - request.current_price) / request.current_price * 100, 1)
        return Recommendation(
            property_id=self.config.property.id,
            room_type=room.id,
            stay_date=request.stay_date,
            as_of=as_of,
            lead_days=lead_days,
            currency=self.config.property.currency,
            base_rate=room.base_rate,
            price=price,
            current_price=request.current_price,
            change_pct=change_pct,
            steps=steps,
            signals={
                "event": night.event,
                "event_name": night.event_name,
                "occupancy": round(occupancy, 3),
                "expected_occupancy": round(expected_final, 3),
                "expected_rooms_booked_by_now": round(expected_now, 2),
                "pace": pace,
                "competitor_median": request.competitor_median,
            },
            rules_version=outcome.rules_version,
        )

    @staticmethod
    def _detail(
        factor: FactorResult,
        night: StayNight,
        request: PricingRequest,
        room: RoomType,
        lead_days: int,
        expected_now: float,
        price_before: float,
    ) -> str:
        """Concrete numbers behind a factor, appended to the rule's reason."""
        match factor.name:
            case "season":
                return month_name[night.month]
            case "weekday":
                return day_name[night.stay_date.weekday()]
            case "event":
                return (night.event_name or "") if night.event != "none" else ""
            case "occupancy":
                return f"{request.rooms_booked}/{room.rooms} rooms booked"
            case "pace":
                return f"{request.rooms_booked} booked vs {expected_now:.1f} expected by now"
            case "lead_time":
                return "arrival today" if lead_days == 0 else f"{lead_days} days before arrival"
            case "competitor" if request.competitor_median is not None:
                return f"median {request.competitor_median:,} vs {round(price_before):,}"
            case _:
                return ""


def price_limits(room: RoomType, current_price: int | None) -> tuple[float, float]:
    """The allowed price range: floor/ceiling, narrowed by the max daily change.

    The floor and ceiling always win over the daily-change band.
    """
    lower, upper = float(room.floor), float(room.ceiling)
    if current_price is not None:
        lower = min(max(lower, current_price * (1 - room.max_daily_change)), upper)
        upper = max(min(upper, current_price * (1 + room.max_daily_change)), lower)
    return lower, upper


def _clamp(
    price: float, room: RoomType, current_price: int | None, lower: float, upper: float
) -> tuple[float, str]:
    change = f"{room.max_daily_change:.0%} vs current {current_price or 0:,}"
    if price > upper:
        if upper == room.ceiling:
            return upper, f"Owner ceiling {room.ceiling:,}"
        return upper, f"Capped at +{change}"
    if price < lower:
        if lower == room.floor:
            return lower, f"Owner floor {room.floor:,}"
        return lower, f"Capped at -{change}"
    return price, "Within owner limits"


def build_forecaster(
    config: PropertyConfig, calendar: HolidayCalendar, history_file: str | Path | None = None
) -> SeasonalBaselineForecaster:
    """Fit the baseline forecast on the owner's booking history, or on a synthetic year."""
    capacity = {room.id: room.rooms for room in config.room_types}
    source = history_file or config.forecast.history_file
    if source:
        bookings = load_bookings_csv(source)
        if not bookings:
            raise PricingError(f"booking history {source} is empty")
        start = min(record.stay_date for record in bookings)
        end = max(record.stay_date for record in bookings)
    else:
        market = SyntheticMarket(config, calendar)
        bookings = simulate(
            market, StaticPolicy(), SAMPLE_HISTORY_START, SAMPLE_HISTORY_END
        ).bookings
        start, end = SAMPLE_HISTORY_START, SAMPLE_HISTORY_END
    return SeasonalBaselineForecaster.fit(
        bookings, start=start, end=end, capacity=capacity, calendar=calendar
    )


def build_engine(
    config: PropertyConfig,
    *,
    history_file: str | Path | None = None,
    forecaster: DemandForecaster | None = None,
) -> PricingEngine:
    calendar = HolidayCalendar(config.property.country)
    rules = PricingRules.load(config.pricing.rules_file)
    if forecaster is None:
        forecaster = build_forecaster(config, calendar, history_file)
    return PricingEngine(config, rules, forecaster, calendar)
