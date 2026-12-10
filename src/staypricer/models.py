"""Request and response models shared by the engine, the CLI and the API."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


class PricingRequest(BaseModel):
    """What the engine needs to price one room type for one stay night."""

    room_type: str = Field(examples=["standard"])
    stay_date: date = Field(examples=["2026-04-30"])
    as_of: date | None = Field(
        default=None, description="Day the price is set; defaults to today", examples=["2026-04-20"]
    )
    rooms_booked: int = Field(default=0, ge=0, description="Rooms already sold for that night")
    competitor_median: int | None = Field(
        default=None, gt=0, description="Median price of comparable nearby properties"
    )
    current_price: int | None = Field(
        default=None, gt=0, description="Price currently published for that night"
    )


class PriceStep(BaseModel):
    """One line of the explanation: how a factor moved the price."""

    factor: str
    label: str
    multiplier: float | None = Field(description="Price multiplier; empty for guardrails/rounding")
    amount: int = Field(description="Change in price caused by this step")
    price_after: int
    reason: str


class Recommendation(BaseModel):
    property_id: str
    room_type: str
    stay_date: date
    as_of: date
    lead_days: int
    currency: str
    base_rate: int
    price: int
    current_price: int | None
    change_pct: float | None = Field(description="Change vs the current price, in percent")
    steps: list[PriceStep]
    signals: dict[str, float | int | str | None] = Field(
        description="The demand signals the rules saw (occupancy, pace, forecast, ...)"
    )
    rules_version: str
