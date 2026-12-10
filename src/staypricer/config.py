"""Property configuration: rooms, base rates and the owner's guardrails."""

from __future__ import annotations

import tomllib
from importlib import resources
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

SAMPLE_CONFIG = "seaside_homestay.toml"


class RoomType(BaseModel):
    """One sellable room type and the owner's limits for it."""

    id: str
    name: str
    rooms: int = Field(gt=0, description="Number of identical rooms of this type")
    base_rate: int = Field(gt=0, description="The owner's normal nightly price")
    floor: int = Field(gt=0, description="Never recommend below this price")
    ceiling: int = Field(gt=0, description="Never recommend above this price")
    max_daily_change: float = Field(
        default=0.20,
        gt=0,
        le=1,
        description="Largest move vs the current price in one repricing run (0.20 = 20%)",
    )

    @model_validator(mode="after")
    def _check_bounds(self) -> RoomType:
        if not self.floor <= self.base_rate <= self.ceiling:
            raise ValueError(f"room type {self.id!r}: need floor <= base_rate <= ceiling")
        return self


class PropertyInfo(BaseModel):
    id: str
    name: str
    city: str = ""
    country: str = Field(default="VN", description="ISO country code used for public holidays")
    currency: str = "VND"


class PricingSettings(BaseModel):
    rules_file: str | None = Field(
        default=None, description="Path to a JDM decision graph; empty uses the bundled rules"
    )
    round_to: int = Field(default=10_000, gt=0, description="Round prices to this step")
    auto_apply_band: float = Field(
        default=0.10,
        ge=0,
        le=1,
        description="Auto-apply a recommendation when it moves the price by at most this share; "
        "0 sends every recommendation to the owner",
    )


class ForecastSettings(BaseModel):
    history_file: str | None = Field(
        default=None,
        description="CSV of past bookings (stay_date, room_type, lead_days, price); "
        "empty uses a synthetic history",
    )


class UnknownRoomTypeError(LookupError):
    """Raised when a request names a room type the property does not have."""


class PropertyConfig(BaseModel):
    property: PropertyInfo
    pricing: PricingSettings = PricingSettings()
    forecast: ForecastSettings = ForecastSettings()
    room_types: list[RoomType] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_unique_rooms(self) -> PropertyConfig:
        ids = [room.id for room in self.room_types]
        if len(ids) != len(set(ids)):
            raise ValueError("room type ids must be unique")
        return self

    def room_type(self, room_type_id: str) -> RoomType:
        for room in self.room_types:
            if room.id == room_type_id:
                return room
        known = ", ".join(room.id for room in self.room_types)
        raise UnknownRoomTypeError(f"unknown room type {room_type_id!r} (known: {known})")

    def total_rooms(self) -> int:
        return sum(room.rooms for room in self.room_types)


def load_config(path: str | Path | None = None) -> PropertyConfig:
    """Load a property config from TOML; without a path, load the bundled sample property."""
    if path is None:
        text = resources.files("staypricer.data").joinpath(SAMPLE_CONFIG).read_text("utf-8")
        base_dir = None
    else:
        file = Path(path)
        text = file.read_text("utf-8")
        base_dir = file.parent
    config = PropertyConfig.model_validate(tomllib.loads(text))
    if base_dir is not None:
        config = _resolve_paths(config, base_dir)
    return config


def _resolve_paths(config: PropertyConfig, base_dir: Path) -> PropertyConfig:
    """Make file paths in the config relative to the config file, not the working directory."""

    def resolve(value: str | None) -> str | None:
        if not value:
            return None
        candidate = Path(value)
        return str(candidate if candidate.is_absolute() else base_dir / candidate)

    pricing = config.pricing.model_copy(update={"rules_file": resolve(config.pricing.rules_file)})
    forecast = config.forecast.model_copy(
        update={"history_file": resolve(config.forecast.history_file)}
    )
    return config.model_copy(update={"pricing": pricing, "forecast": forecast})
