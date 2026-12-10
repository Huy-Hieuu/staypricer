from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest

from staypricer.config import PropertyConfig, load_config
from staypricer.engine import PricingEngine, build_engine


class FlatForecaster:
    """Same forecast for every night, so expected prices can be worked out by hand."""

    def __init__(self, occupancy: float = 0.6, share: float = 0.5) -> None:
        self.occupancy = occupancy
        self.share = share

    def expected_occupancy(self, room_type: str, stay_date: date) -> float:
        return self.occupancy

    def booked_share(self, lead_days: int) -> float:
        return self.share


@pytest.fixture(scope="session")
def config() -> PropertyConfig:
    return load_config()


@pytest.fixture(scope="session")
def engine(config: PropertyConfig) -> PricingEngine:
    return build_engine(config, forecaster=FlatForecaster())


@pytest.fixture
def make_engine() -> Callable[[PropertyConfig], PricingEngine]:
    def factory(custom: PropertyConfig) -> PricingEngine:
        return build_engine(custom, forecaster=FlatForecaster())

    return factory
