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
    plt = _pyplot()
    steps = [step for step in recommendation.steps if step.amount != 0]
    labels = ["Base rate", *[step.label for step in steps], "Recommended"]
    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=160)

    ax.bar(0, recommendation.base_rate, color=TOTAL_COLOR, width=0.62)
    ax.text(0, recommendation.base_rate, f"{recommendation.base_rate:,}", ha="center", va="bottom")
    running = recommendation.base_rate
    for index, step in enumerate(steps, start=1):
        bottom = running if step.amount > 0 else running + step.amount
        color = UP_COLOR if step.amount > 0 else DOWN_COLOR
        ax.bar(index, abs(step.amount), bottom=bottom, color=color, width=0.62)
        ax.text(
            index,
            max(running, running + step.amount),
            f"{step.amount:+,}",
            ha="center",
            va="bottom",
            color=color,
            fontweight="bold",
        )
        ax.plot([index - 1.31, index + 0.31], [running, running], color="#9aa5b1", lw=0.8)
        running += step.amount
    last = len(steps) + 1
    ax.bar(last, recommendation.price, color=DYNAMIC_COLOR, width=0.62)
    ax.text(
        last,
        recommendation.price,
        f"{recommendation.price:,}",
        ha="center",
        va="bottom",
        fontweight="bold",
    )
    ax.set_xticks(range(len(labels)), labels, rotation=0)
    ax.yaxis.set_major_formatter(lambda value, _: f"{value / 1000:,.0f}k")
    ax.set_ylabel(f"Price per night ({recommendation.currency})")
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.set_ylim(0, max(recommendation.price, recommendation.base_rate, running) * 1.18)
    night = recommendation.stay_date.strftime("%a %d %b %Y")
    event = recommendation.signals.get("event_name")
    fig.suptitle(
        f"Why {room_name} on {night} costs {recommendation.price:,} {recommendation.currency}",
        x=0.01,
        ha="left",
        fontsize=14,
        fontweight="bold",
        color=TEXT_COLOR,
    )
    subtitle = f"Priced {recommendation.lead_days} days ahead"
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
