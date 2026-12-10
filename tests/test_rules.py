from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

import pytest

from staypricer.rule_engine import FACTORS, PricingRules, RulesError

NEUTRAL: dict[str, Any] = {
    "base_rate": 1000,
    "month": 5,
    "day_of_week": "wed",
    "event": "none",
    "occupancy": 0.0,
    "pace": 1.0,
    "lead_days": 30,
    "has_competitor": False,
    "competitor_median": 0,
}


@pytest.fixture(scope="module")
def rules() -> PricingRules:
    return PricingRules.load()


def factor(rules: PricingRules, name: str, **changes: Any) -> float:
    outcome = rules.evaluate({**NEUTRAL, **changes})
    return next(f.multiplier for f in outcome.factors if f.name == name)


def test_bundled_rules_are_versioned(rules: PricingRules) -> None:
    assert rules.declared_version == "2026.12.0"
    assert rules.version == f"2026.12.0+{rules.sha256[:8]}"
    outcome = rules.evaluate(NEUTRAL)
    assert [f.name for f in outcome.factors] == [name for name, _ in FACTORS]
    assert all(f.reason for f in outcome.factors)


@pytest.mark.parametrize(
    ("month", "expected"),
    [(1, 1.10), (4, 1.10), (5, 1.00), (7, 1.15), (10, 0.85), (12, 1.05)],
)
def test_season(rules: PricingRules, month: int, expected: float) -> None:
    assert factor(rules, "season", month=month) == pytest.approx(expected)


@pytest.mark.parametrize(("day", "expected"), [("fri", 1.15), ("sat", 1.25), ("mon", 0.92)])
def test_weekday(rules: PricingRules, day: str, expected: float) -> None:
    assert factor(rules, "weekday", day_of_week=day) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("event", "expected"),
    [("tet", 1.40), ("holiday", 1.30), ("holiday_eve", 1.20), ("none", 1.00)],
)
def test_holidays(rules: PricingRules, event: str, expected: float) -> None:
    assert factor(rules, "event", event=event) == pytest.approx(expected)


@pytest.mark.parametrize(("occupancy", "expected"), [(0.9, 1.12), (0.7, 1.05), (0.3, 1.00)])
def test_occupancy(rules: PricingRules, occupancy: float, expected: float) -> None:
    assert factor(rules, "occupancy", occupancy=occupancy) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("pace", "expected"), [(2.0, 1.10), (1.2, 1.05), (1.0, 1.00), (0.6, 0.95), (0.2, 0.90)]
)
def test_pace(rules: PricingRules, pace: float, expected: float) -> None:
    assert factor(rules, "pace", pace=pace) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("lead_days", "occupancy", "expected"),
    [(0, 0.2, 0.88), (3, 0.2, 0.94), (3, 0.6, 1.00), (20, 0.0, 1.00)],
)
def test_lead_time(rules: PricingRules, lead_days: int, occupancy: float, expected: float) -> None:
    got = factor(rules, "lead_time", lead_days=lead_days, occupancy=occupancy)
    assert got == pytest.approx(expected)


# With the neutral context the price before the competitor step is 1000 * 0.92 = 920.
@pytest.mark.parametrize(
    ("competitor", "expected"),
    [
        (None, 1.00),  # no data: no move
        (920, 1.00),  # in line
        (1104, 1.10),  # 20% below market: move half of the gap up
        (2000, 1.20),  # far below market: capped
        (736, 0.90),  # 20% above market: move half of the gap down
        (460, 0.85),  # far above market: capped
    ],
)
def test_competitor_pull(rules: PricingRules, competitor: int | None, expected: float) -> None:
    got = factor(
        rules,
        "competitor",
        has_competitor=competitor is not None,
        competitor_median=competitor or 0,
    )
    assert got == pytest.approx(expected)


def test_custom_rules_file_gets_its_own_version(tmp_path: Path) -> None:
    graph = json.loads(
        resources.files("staypricer.rules").joinpath("pricing_rules.jdm.json").read_text("utf-8")
    )
    for node in graph["nodes"]:
        for expression in node.get("content", {}).get("expressions", []):
            if expression["key"] == "rules_version":
                expression["value"] = "'my-hotel-1'"
    path = tmp_path / "custom.jdm.json"
    path.write_text(json.dumps(graph), encoding="utf-8")

    custom = PricingRules.load(path)

    assert custom.declared_version == "my-hotel-1"
    assert custom.source == str(path)


def test_rules_missing_a_factor_are_rejected(tmp_path: Path) -> None:
    passthrough = {
        "nodes": [
            {"id": "in", "type": "inputNode", "name": "Request", "position": {"x": 0, "y": 0}},
            {"id": "out", "type": "outputNode", "name": "Response", "position": {"x": 200, "y": 0}},
        ],
        "edges": [{"id": "e", "type": "edge", "sourceId": "in", "targetId": "out"}],
    }
    path = tmp_path / "empty.jdm.json"
    path.write_text(json.dumps(passthrough), encoding="utf-8")

    with pytest.raises(RulesError, match="season_factor"):
        PricingRules.load(path).evaluate(NEUTRAL)


def test_unparseable_rules_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "broken.jdm.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(RulesError):
        PricingRules.load(path)
