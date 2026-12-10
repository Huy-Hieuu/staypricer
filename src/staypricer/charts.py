"""README charts: monthly backtest revenue and a price explanation waterfall.

Needs the optional `charts` extra (`pip install "staypricer[charts]"`).
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Any

from staypricer.backtest import BacktestReport
from staypricer.models import Recommendation

STATIC_COLOR = "#9aa5b1"
DYNAMIC_COLOR = "#0f766e"
UP_COLOR = "#0f766e"
DOWN_COLOR = "#c2410c"
TOTAL_COLOR = "#334155"
TEXT_COLOR = "#1f2933"
GRID_COLOR = "#e4e7eb"


def _pyplot() -> ModuleType:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise RuntimeError('charts need matplotlib: pip install "staypricer[charts]"') from exc
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 11,
            "axes.edgecolor": GRID_COLOR,
            "axes.labelcolor": TEXT_COLOR,
            "xtick.color": TEXT_COLOR,
            "ytick.color": TEXT_COLOR,
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )
    return plt


def _millions(value: float) -> str:
    return f"{value / 1_000_000:,.0f}M"


def plot_backtest(report: BacktestReport, path: str | Path) -> Path:
    plt = _pyplot()
    labels = [month.month.split()[0] for month in report.months]
    static = [month.static_revenue for month in report.months]
    dynamic = [month.dynamic_revenue for month in report.months]
    positions = range(len(labels))
    width = 0.38

    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=160)
    ax.bar(
        [p - width / 2 for p in positions], static, width, color=STATIC_COLOR, label="Static price"
    )
    ax.bar(
        [p + width / 2 for p in positions],
        dynamic,
        width,
        color=DYNAMIC_COLOR,
        label="staypricer (dynamic)",
    )
    ax.set_xticks(list(positions), labels)
    ax.yaxis.set_major_formatter(lambda value, _: _millions(value))
    ax.set_ylabel(f"Room revenue ({report.currency})")
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper left")
    year = report.start.year if report.start.year == report.end.year else ""
    fig.suptitle(
        f"{report.property_name} (synthetic data): monthly room revenue {year}".strip(),
        x=0.01,
        ha="left",
        fontsize=14,
        fontweight="bold",
        color=TEXT_COLOR,
    )
    ax.set_title(
        f"Revenue {report.change_pct('revenue'):+.1f}%   ·   "
        f"RevPAR {report.change_pct('revpar'):+.1f}%"
        f"   ·   ADR {report.change_pct('adr'):+.1f}%   ·   occupancy "
        f"{report.static.occupancy:.0%} → {report.dynamic.occupancy:.0%}",
        loc="left",
        fontsize=11,
        color=DYNAMIC_COLOR,
        pad=12,
    )
    fig.tight_layout()
    return _save(fig, plt, path)


def plot_recommendation(recommendation: Recommendation, room_name: str, path: str | Path) -> Path:
    """Horizontal waterfall: base rate on top, one bar per step, recommendation at the bottom."""
    plt = _pyplot()
    steps = [step for step in recommendation.steps if step.amount != 0]
    labels = [
        "Base rate",
        *[
            f"{step.label}  x{step.multiplier:.2f}" if step.multiplier is not None else step.label
            for step in steps
        ],
        "Recommended",
    ]
    fig, ax = plt.subplots(figsize=(11, 5.6), dpi=160)
    height = 0.62
    running = recommendation.base_rate
    peak = max(recommendation.base_rate, recommendation.price)
    pad = peak * 0.012

    ax.barh(0, recommendation.base_rate, color=TOTAL_COLOR, height=height)
    ax.text(recommendation.base_rate + pad, 0, f"{recommendation.base_rate:,}", va="center")
    for row, step in enumerate(steps, start=1):
        after = running + step.amount
        color = UP_COLOR if step.amount > 0 else DOWN_COLOR
        ax.plot([running, running], [row - 1 - height / 2, row + height / 2], color=GRID_COLOR)
        ax.barh(row, abs(step.amount), left=min(running, after), color=color, height=height)
        ax.text(
            max(running, after) + pad,
            row,
            f"{step.amount:+,}",
            va="center",
            color=color,
            fontweight="bold",
        )
        running = after
        peak = max(peak, running)
    last = len(steps) + 1
    ax.plot([running, running], [last - 1 - height / 2, last + height / 2], color=GRID_COLOR)
    ax.barh(last, recommendation.price, color=DYNAMIC_COLOR, height=height)
    ax.text(
        recommendation.price + pad,
        last,
        f"{recommendation.price:,} {recommendation.currency}",
        va="center",
        fontweight="bold",
    )

    ax.set_yticks(range(len(labels)), labels)
    ax.invert_yaxis()
    ax.tick_params(axis="y", length=0)
    ax.xaxis.set_major_formatter(lambda value, _: f"{value / 1000:,.0f}k")
    ax.set_xlim(0, peak * 1.2)
    ax.grid(axis="x", color=GRID_COLOR, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines["left"].set_visible(False)

    night = recommendation.stay_date.strftime("%a %d %b %Y")
    fig.suptitle(
        f"Why {room_name} on {night} costs {recommendation.price:,} {recommendation.currency}",
        x=0.01,
        ha="left",
        fontsize=14,
        fontweight="bold",
        color=TEXT_COLOR,
    )
    subtitle = f"Priced {recommendation.lead_days} days ahead"
    event = recommendation.signals.get("event_name")
    if event and recommendation.signals.get("event") != "none":
        subtitle += f" · {event}"
    subtitle += f" · rules {recommendation.rules_version}"
    ax.set_title(subtitle, loc="left", fontsize=11, color="#52606d", pad=12)
    fig.tight_layout()
    return _save(fig, plt, path)


def _save(fig: Any, plt: ModuleType, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(target, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return target
