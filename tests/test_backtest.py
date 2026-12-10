from __future__ import annotations

from collections import Counter
from datetime import date

import pytest

from staypricer.backtest import BacktestReport, run_backtest
from staypricer.config import PropertyConfig
from staypricer.synthetic import StaticPolicy, SyntheticMarket, simulate


@pytest.fixture(scope="module")
def holiday_report(config: PropertyConfig) -> BacktestReport:
    return run_backtest(config, date(2026, 4, 15), date(2026, 5, 15))


def test_market_is_reproducible(config: PropertyConfig) -> None:
    room = config.room_types[0]
    night = date(2026, 7, 11)
    same = SyntheticMarket(config, seed=7)
    assert same.requests(room, night) == SyntheticMarket(config, seed=7).requests(room, night)
    assert same.requests(room, night) != SyntheticMarket(config, seed=8).requests(room, night)


def test_simulation_never_oversells(config: PropertyConfig) -> None:
    market = SyntheticMarket(config)
    result = simulate(market, StaticPolicy(), date(2026, 4, 25), date(2026, 5, 5))
    sold = Counter((booking.room_type, booking.stay_date) for booking in result.bookings)
    rooms = {room.id: room.rooms for room in config.room_types}
    assert sold
    assert all(count <= rooms[room_type] for (room_type, _), count in sold.items())
    assert result.rooms_available == 11 * config.total_rooms()


def test_backtest_is_deterministic(config: PropertyConfig, holiday_report: BacktestReport) -> None:
    again = run_backtest(config, date(2026, 4, 15), date(2026, 5, 15))
    assert again.to_dict() == holiday_report.to_dict()


def test_dynamic_pricing_earns_more_around_the_holidays(holiday_report: BacktestReport) -> None:
    assert holiday_report.dynamic.revenue > holiday_report.static.revenue
    assert holiday_report.dynamic.revpar > holiday_report.static.revpar
    assert [month.month for month in holiday_report.months] == ["Apr 2026", "May 2026"]


def test_report_shape(holiday_report: BacktestReport) -> None:
    report = holiday_report.to_dict()
    assert set(report["change_pct"]) == {"revenue", "adr", "occupancy", "revpar"}
    assert report["static"]["room_nights_available"] == 31 * 10
    assert 0 < report["dynamic"]["occupancy"] <= 1


def test_full_year_dynamic_beats_static(config: PropertyConfig) -> None:
    report = run_backtest(config, date(2026, 1, 1), date(2026, 12, 31))
    assert report.change_pct("revpar") > 0
    assert report.change_pct("revenue") > 0


def test_backtest_rejects_reversed_dates(config: PropertyConfig) -> None:
    with pytest.raises(ValueError, match="before its start"):
        run_backtest(config, date(2026, 5, 1), date(2026, 4, 1))
