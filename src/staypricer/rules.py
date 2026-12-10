"""The versioned pricing decision model, run by the GoRules ZEN engine.

The rules live in a JDM decision graph (`rules/pricing_rules.jdm.json`): one decision table per
demand factor, each returning a price multiplier and a human-readable reason. The file can be
opened and edited in the free GoRules editor (https://editor.gorules.io) and is kept under
version control; every recommendation records the rules version and content hash it used.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import zen

BUNDLED_RULES = "pricing_rules.jdm.json"

# Order matters: each factor multiplies the price produced by the ones before it, which is how
# the explanation shows each factor's contribution in money.
FACTORS: tuple[tuple[str, str], ...] = (
    ("season", "Season"),
    ("weekday", "Day of week"),
    ("event", "Holidays"),
    ("occupancy", "Occupancy"),
    ("pace", "Booking pace"),
    ("lead_time", "Lead time"),
    ("competitor", "Competitors"),
)

_PROBE_CONTEXT: dict[str, Any] = {
    "base_rate": 100,
    "month": 5,
    "day_of_week": "wed",
    "event": "none",
    "occupancy": 0.0,
    "pace": 1.0,
    "lead_days": 30,
    "has_competitor": False,
    "competitor_median": 0,
}


class RulesError(RuntimeError):
    """The decision graph could not be loaded or returned an unusable result."""


@dataclass(frozen=True, slots=True)
class FactorResult:
    name: str
    label: str
    multiplier: float
    reason: str


@dataclass(frozen=True, slots=True)
class RulesOutcome:
    factors: tuple[FactorResult, ...]
    rules_version: str


class PricingRules:
    """A loaded decision graph plus its version metadata."""

    def __init__(self, content: str, source: str) -> None:
        self.source = source
        self.sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
        self._engine = zen.ZenEngine()
        try:
            self._decision = self._engine.create_decision(content)
        except Exception as exc:
            raise RulesError(f"cannot load pricing rules from {source}: {exc}") from exc
        self.declared_version = self._evaluate(_PROBE_CONTEXT).get("rules_version", "unversioned")
        self.version = f"{self.declared_version}+{self.sha256[:8]}"

    @classmethod
    def load(cls, path: str | Path | None = None) -> PricingRules:
        """Load rules from a JDM file, or the bundled rules when no path is given."""
        if path is None:
            bundled = resources.files("staypricer.rules").joinpath(BUNDLED_RULES)
            return cls(bundled.read_text("utf-8"), f"bundled:{BUNDLED_RULES}")
        file = Path(path)
        return cls(file.read_text("utf-8"), str(file))

    def evaluate(self, context: dict[str, Any]) -> RulesOutcome:
        result = self._evaluate(context)
        factors = []
        for name, label in FACTORS:
            try:
                multiplier = float(result[f"{name}_factor"])
                reason = str(result[f"{name}_reason"])
            except (KeyError, TypeError, ValueError) as exc:
                raise RulesError(
                    f"rules {self.source} must output {name}_factor and {name}_reason"
                ) from exc
            if multiplier <= 0:
                raise RulesError(f"rules {self.source} returned {name}_factor={multiplier}")
            factors.append(FactorResult(name, label, multiplier, reason))
        return RulesOutcome(tuple(factors), self.version)

    def _evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._decision.evaluate(context)
        except Exception as exc:
            raise RulesError(f"pricing rules {self.source} failed: {exc}") from exc
        result: dict[str, Any] = response["result"]
        return result
