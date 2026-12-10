"""Command-line interface: `staypricer demo`, `recommend`, `approve`, `backtest`, `serve`, ..."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from staypricer import __version__
from staypricer.approval import (
    DecisionError,
    DecisionStatus,
    DecisionStore,
    RecommendationNotFoundError,
    RecordedRecommendation,
)
from staypricer.backtest import BacktestReport, run_backtest
from staypricer.config import PropertyConfig, RoomType, UnknownRoomTypeError, load_config
from staypricer.engine import PricingEngine, PricingError, build_engine
from staypricer.market_csv import load_market_csv
from staypricer.models import PricingRequest, Recommendation
from staypricer.synthetic import SyntheticMarket

app = typer.Typer(
    help="Dynamic nightly-rate engine for small hotels and homestays.",
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode="rich",
)
console = Console()

# The demo prices the nights around Reunification Day (30 Apr) and Labor Day (1 May) 2026.
DEMO_AS_OF = date(2026, 4, 20)
DEMO_FIRST_NIGHT = date(2026, 4, 24)
DEMO_NIGHTS = 10
DEMO_EXPLAIN = (date(2026, 4, 30), "standard")
BACKTEST_START = date(2026, 1, 1)
BACKTEST_END = date(2026, 12, 31)
DATE_FORMAT = "%Y-%m-%d"

ConfigOption = Annotated[
    Path | None,
    typer.Option(
        "--config",
        "-c",
        envvar="STAYPRICER_CONFIG",
        help="Property config TOML. Default: the bundled Seaside Homestay sample.",
    ),
]
DbOption = Annotated[
    Path,
    typer.Option(
        "--db", envvar="STAYPRICER_DB", help="SQLite file for recommendations and decisions."
    ),
]
JsonOption = Annotated[bool, typer.Option("--json", help="Print JSON instead of tables.")]
NoteOption = Annotated[str | None, typer.Option("--note", help="Why (kept with the decision).")]
ByOption = Annotated[str, typer.Option("--by", help="Who decided.")]

STATUS_STYLE = {
    DecisionStatus.PENDING: "[yellow]needs approval[/]",
    DecisionStatus.AUTO_APPLIED: "[green]auto-applied[/]",
    DecisionStatus.APPROVED: "[green]approved[/]",
    DecisionStatus.OVERRIDDEN: "[cyan]overridden[/]",
    DecisionStatus.REJECTED: "[red]rejected[/]",
}


def _version(value: bool) -> None:
    if value:
        console.print(f"staypricer {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool | None,
        typer.Option("--version", callback=_version, is_eager=True, help="Show the version."),
    ] = None,
) -> None:
    """Suggest each night's room price from season, holidays, demand and competitors."""


def money(value: int | float | None) -> str:
    return "-" if value is None else f"{round(value):,}"


def _night(day: date) -> str:
    return day.strftime("%a %d %b")


def _change(recommendation: Recommendation) -> str:
    if recommendation.change_pct is None:
        return "-"
    style = (
        "green" if recommendation.change_pct > 0 else "red" if recommendation.change_pct < 0 else ""
    )
    text = f"{recommendation.change_pct:+.1f}%"
    return f"[{style}]{text}[/]" if style else text


def _fail(message: str) -> typer.Exit:
    console.print(f"[red]error:[/] {message}")
    return typer.Exit(code=1)


def recommendations_table(
    title: str, config: PropertyConfig, rows: list[tuple[Recommendation, DecisionStatus | None]]
) -> Table:
    table = Table(title=title, title_justify="left", title_style="bold", header_style="bold")
    show_room = len({recommendation.room_type for recommendation, _ in rows}) > 1
    table.add_column("Night")
    if show_room:
        table.add_column("Room")
    table.add_column("Holiday")
    table.add_column("Booked", justify="right")
    table.add_column("Market", justify="right")
    table.add_column("Current", justify="right")
    table.add_column("Recommended", justify="right", style="bold")
    table.add_column("Change", justify="right")
    if any(status is not None for _, status in rows):
        table.add_column("Decision")
    for recommendation, status in rows:
        room = config.room_type(recommendation.room_type)
        booked = round(float(recommendation.signals["occupancy"] or 0) * room.rooms)
        event = (
            recommendation.signals["event_name"]
            if recommendation.signals["event"] != "none"
            else ""
        )
        cells = [_night(recommendation.stay_date)]
        if show_room:
            cells.append(room.name)
        cells += [
            str(event or ""),
            f"{booked}/{room.rooms}",
            money(recommendation.signals["competitor_median"]),  # type: ignore[arg-type]
            money(recommendation.current_price),
            money(recommendation.price),
            _change(recommendation),
        ]
        if status is not None:
            cells.append(STATUS_STYLE[status])
        table.add_row(*cells)
    return table


def explanation_panel(recommendation: Recommendation, config: PropertyConfig) -> Panel:
    room = config.room_type(recommendation.room_type)
    table = Table(box=None, show_header=True, header_style="bold", pad_edge=False)
    table.add_column("Step")
    table.add_column("x", justify="right")
    table.add_column("Change", justify="right")
    table.add_column("Price", justify="right")
    table.add_column("Why")
    table.add_row("Base rate", "", "", money(recommendation.base_rate), "Owner's normal price")
    for step in recommendation.steps:
        style = "green" if step.amount > 0 else "red" if step.amount < 0 else "dim"
        table.add_row(
            step.label,
            f"{step.multiplier:.2f}" if step.multiplier is not None else "",
            f"[{style}]{step.amount:+,}[/]" if step.amount else "[dim]0[/]",
            money(step.price_after),
            step.reason,
        )
    title = (
        f"[bold]{room.name}, {recommendation.stay_date.strftime('%a %d %b %Y')}[/]: "
        f"{money(recommendation.price)} {recommendation.currency}"
    )
    subtitle = f"priced {recommendation.as_of} · rules {recommendation.rules_version}"
    return Panel(table, title=title, title_align="left", subtitle=subtitle, subtitle_align="right")


def backtest_table(report: BacktestReport) -> Table:
    table = Table(
        title=f"Backtest: {report.property_name}, {report.start} to {report.end}",
        caption=f"{report.rooms} rooms · synthetic demand · same guests for both policies",
        title_justify="left",
        caption_justify="left",
        title_style="bold",
        header_style="bold",
    )
    table.add_column("Metric")
    table.add_column("Static price", justify="right")
    table.add_column("staypricer", justify="right", style="bold")
    table.add_column("Change", justify="right")
    rows = (
        ("Revenue", "revenue", money),
        ("Room-nights sold", "room_nights_sold", money),
        ("Occupancy", "occupancy", lambda value: f"{value:.1%}"),
        ("ADR", "adr", money),
        ("RevPAR", "revpar", money),
    )
    for label, metric, fmt in rows:
        change = report.change_pct(metric)
        style = "green" if change > 0 else "red"
        table.add_row(
            label,
            fmt(getattr(report.static, metric)),
            fmt(getattr(report.dynamic, metric)),
            f"[{style}]{change:+.1f}%[/]",
        )
    return table


def _engine(config: PropertyConfig, history: Path | None = None) -> PricingEngine:
    return build_engine(config, history_file=history)


@app.command()
def demo(config_path: ConfigOption = None) -> None:
    """Price the sample homestay around the 30 Apr - 1 May holidays and run a backtest."""
    config = load_config(config_path)
    engine = _engine(config)
    market = SyntheticMarket(config, engine.calendar)
    with DecisionStore() as store:
        rows_by_room = [
            (room, _record_demo_nights(engine, market, store, config, room))
            for room in config.room_types
        ]
        pending = len(store.find(DecisionStatus.PENDING))
        applied = len(store.find(DecisionStatus.AUTO_APPLIED))
    console.print(
        Panel.fit(
            f"[bold]{config.property.name}[/] · {config.property.city} · "
            f"{config.total_rooms()} rooms · prices in {config.property.currency}\n"
            f"Pricing the next {DEMO_NIGHTS} nights as of [bold]{DEMO_AS_OF:%a %d %b %Y}[/] "
            "with synthetic bookings and competitor prices.",
            title="staypricer demo",
            title_align="left",
        )
    )
    for room, rows in rows_by_room:
        console.print(recommendations_table(room.name, config, rows))
    explained = next(
        recommendation
        for _, rows in rows_by_room
        for recommendation, _ in rows
        if (recommendation.stay_date, recommendation.room_type) == DEMO_EXPLAIN
    )
    console.print(explanation_panel(explained, config))
    console.print(
        f"{applied} recommendations moved the price by "
        f"{config.pricing.auto_apply_band:.0%} or less "
        f"and were applied automatically; {pending} wait for the owner's approval.\n"
    )
    with console.status("Running the 2026 backtest..."):
        report = run_backtest(config, BACKTEST_START, BACKTEST_END)
    console.print(backtest_table(report))
    console.print(
        "\nNext: [bold]staypricer recommend --date 2026-08-30 --nights 4 --as-of 2026-08-15[/] · "
        "[bold]staypricer serve[/] (API docs at http://127.0.0.1:8000/docs)"
    )


def _record_demo_nights(
    engine: PricingEngine,
    market: SyntheticMarket,
    store: DecisionStore,
    config: PropertyConfig,
    room: RoomType,
) -> list[tuple[Recommendation, DecisionStatus | None]]:
    rows: list[tuple[Recommendation, DecisionStatus | None]] = []
    for offset in range(DEMO_NIGHTS):
        stay_date = DEMO_FIRST_NIGHT + timedelta(days=offset)
        recommendation = engine.recommend(market.pricing_request(room, stay_date, DEMO_AS_OF))
        recorded = store.record(recommendation, config.pricing.auto_apply_band)
        rows.append((recommendation, recorded.status))
    return rows


@app.command()
def recommend(
    stay_date: Annotated[
        datetime | None,
        typer.Option("--date", "-d", formats=[DATE_FORMAT], help="First night to price."),
    ] = None,
    nights: Annotated[
        int, typer.Option("--nights", "-n", min=1, max=365, help="Nights to price.")
    ] = 1,
    room_type: Annotated[
        str | None, typer.Option("--room-type", "-r", help="Room type id. Default: all.")
    ] = None,
    as_of: Annotated[
        datetime | None,
        typer.Option("--as-of", formats=[DATE_FORMAT], help="Pricing date. Default: today."),
    ] = None,
    booked: Annotated[
        int | None, typer.Option("--booked", min=0, help="Rooms already sold.")
    ] = None,
    competitor: Annotated[
        int | None, typer.Option("--competitor", min=1, help="Competitor median price.")
    ] = None,
    current: Annotated[
        int | None, typer.Option("--current", min=1, help="Currently published price.")
    ] = None,
    market_file: Annotated[
        Path | None,
        typer.Option("--market", help="CSV snapshot: stay_date, room_type, rooms_booked, ..."),
    ] = None,
    history: Annotated[
        Path | None, typer.Option("--history", help="CSV of past bookings for the forecast.")
    ] = None,
    explain: Annotated[
        bool, typer.Option("--explain", "-e", help="Show the explanation for every night.")
    ] = False,
    record: Annotated[
        bool, typer.Option("--record", help="Save to the decision log (auto-apply or queue).")
    ] = False,
    db: DbOption = Path("staypricer.db"),
    as_json: JsonOption = False,
    config_path: ConfigOption = None,
) -> None:
    """Recommend prices with an explanation of every factor.

    Without --market or explicit --booked/--competitor/--current values, the bundled synthetic
    market supplies bookings and competitor prices.
    """
    config = load_config(config_path)
    pricing_date = as_of.date() if as_of else date.today()
    first_night = stay_date.date() if stay_date else None
    try:
        engine = _engine(config, history)
        requests = _requests(
            config,
            engine,
            first_night,
            nights,
            room_type,
            pricing_date,
            booked,
            competitor,
            current,
            market_file,
        )
        recommendations = [engine.recommend(request) for request in requests]
    except (PricingError, UnknownRoomTypeError, ValueError) as exc:
        raise _fail(str(exc)) from exc

    statuses: list[DecisionStatus | None] = [None] * len(recommendations)
    recorded: list[RecordedRecommendation] = []
    if record:
        with DecisionStore(db) as store:
            recorded = [
                store.record(rec, config.pricing.auto_apply_band) for rec in recommendations
            ]
        statuses = [item.status for item in recorded]

    if as_json:
        payload = recorded if record else recommendations
        typer.echo(json.dumps([item.model_dump(mode="json") for item in payload], indent=2))
        return
    console.print(
        recommendations_table(
            f"{config.property.name}: priced {pricing_date}",
            config,
            list(zip(recommendations, statuses, strict=True)),
        )
    )
    if explain or len(recommendations) == 1:
        for recommendation in recommendations:
            console.print(explanation_panel(recommendation, config))
    if record:
        ids = ", ".join(str(item.id) for item in recorded if item.status is DecisionStatus.PENDING)
        if ids:
            console.print(f"Waiting for approval: {ids}  ->  staypricer approve <id>")


def _requests(
    config: PropertyConfig,
    engine: PricingEngine,
    stay_date: date | None,
    nights: int,
    room_type: str | None,
    as_of: date,
    booked: int | None,
    competitor: int | None,
    current: int | None,
    market_file: Path | None,
) -> list[PricingRequest]:
    if market_file is not None:
        requests = load_market_csv(market_file, as_of)
        return [r for r in requests if room_type is None or r.room_type == room_type]
    if stay_date is None:
        raise ValueError("pass --date (or --market with a CSV snapshot)")
    rooms = [config.room_type(room_type)] if room_type else config.room_types
    explicit = booked is not None or competitor is not None or current is not None
    market = None if explicit else SyntheticMarket(config, engine.calendar)
    if market is not None:
        console.print("[dim]Using the synthetic sample market (bookings, competitor prices).[/]")
    requests = []
    for offset in range(nights):
        night = stay_date + timedelta(days=offset)
        for room in rooms:
            if market is not None:
                requests.append(market.pricing_request(room, night, as_of))
            else:
                requests.append(
                    PricingRequest(
                        room_type=room.id,
                        stay_date=night,
                        as_of=as_of,
                        rooms_booked=booked or 0,
                        competitor_median=competitor,
                        current_price=current,
                    )
                )
    return requests


def _decision_table(items: list[RecordedRecommendation], config: PropertyConfig) -> Table:
    table = Table(header_style="bold")
    for column in ("ID", "Night", "Room", "Current", "Recommended", "Final", "Status", "Note"):
        table.add_column(
            column,
            justify="right" if column in {"ID", "Current", "Recommended", "Final"} else "left",
        )
    for item in items:
        rec = item.recommendation
        table.add_row(
            str(item.id),
            _night(rec.stay_date),
            config.room_type(rec.room_type).name,
            money(rec.current_price),
            money(rec.price),
            money(item.final_price),
            STATUS_STYLE[item.status],
            item.note or "",
        )
    return table


@app.command()
def decisions(
    status: Annotated[
        DecisionStatus | None, typer.Option("--status", "-s", help="Only this status.")
    ] = None,
    db: DbOption = Path("staypricer.db"),
    config_path: ConfigOption = None,
) -> None:
    """List recorded recommendations and the decisions on them."""
    config = load_config(config_path)
    with DecisionStore(db) as store:
        items = store.find(status)
    if not items:
        console.print(
            "No recommendations recorded yet. Try: staypricer recommend --date ... --record"
        )
        return
    console.print(_decision_table(items, config))


@app.command()
def pending(db: DbOption = Path("staypricer.db"), config_path: ConfigOption = None) -> None:
    """List recommendations waiting for the owner's approval."""
    decisions(DecisionStatus.PENDING, db, config_path)


def _decide(action: str, recommendation_id: int, db: Path, **kwargs: object) -> None:
    with DecisionStore(db) as store:
        try:
            item: RecordedRecommendation = getattr(store, action)(recommendation_id, **kwargs)
        except (DecisionError, RecommendationNotFoundError) as exc:
            raise _fail(str(exc)) from exc
    console.print(
        f"Recommendation {item.id} {STATUS_STYLE[item.status]}: "
        f"final price {money(item.final_price)}"
    )


@app.command()
def approve(
    recommendation_id: Annotated[int, typer.Argument(help="Recommendation id.")],
    note: NoteOption = None,
    by: ByOption = "owner",
    db: DbOption = Path("staypricer.db"),
) -> None:
    """Approve a pending recommendation as is."""
    _decide("approve", recommendation_id, db, by=by, note=note)


@app.command()
def override(
    recommendation_id: Annotated[int, typer.Argument(help="Recommendation id.")],
    price: Annotated[int, typer.Option("--price", "-p", min=1, help="The price to use instead.")],
    note: NoteOption = None,
    by: ByOption = "owner",
    db: DbOption = Path("staypricer.db"),
) -> None:
    """Replace a recommendation with the owner's own price."""
    _decide("override", recommendation_id, db, price=price, by=by, note=note)


@app.command()
def reject(
    recommendation_id: Annotated[int, typer.Argument(help="Recommendation id.")],
    note: NoteOption = None,
    by: ByOption = "owner",
    db: DbOption = Path("staypricer.db"),
) -> None:
    """Reject a pending recommendation and keep the current price."""
    _decide("reject", recommendation_id, db, by=by, note=note)


@app.command()
def backtest(
    start: Annotated[
        datetime | None, typer.Option(formats=[DATE_FORMAT], help="First night. [2026-01-01]")
    ] = None,
    end: Annotated[
        datetime | None, typer.Option(formats=[DATE_FORMAT], help="Last night. [2026-12-31]")
    ] = None,
    seed: Annotated[int, typer.Option(help="Seed of the synthetic market.")] = 7,
    as_json: JsonOption = False,
    config_path: ConfigOption = None,
) -> None:
    """Compare dynamic pricing with a static price on a synthetic year of demand."""
    config = load_config(config_path)
    try:
        report = run_backtest(
            config,
            start.date() if start else BACKTEST_START,
            end.date() if end else BACKTEST_END,
            seed,
        )
    except ValueError as exc:
        raise _fail(str(exc)) from exc
    if as_json:
        typer.echo(json.dumps(report.to_dict(), indent=2))
        return
    console.print(backtest_table(report))


@app.command()
def charts(
    out: Annotated[Path, typer.Option("--out", help="Output folder.")] = Path("docs/images"),
    config_path: ConfigOption = None,
) -> None:
    """Draw the README charts (needs the 'charts' extra)."""
    from staypricer.charts import plot_backtest, plot_recommendation

    config = load_config(config_path)
    engine = _engine(config)
    market = SyntheticMarket(config, engine.calendar)
    stay_date, room_id = DEMO_EXPLAIN
    room = config.room_type(room_id)
    recommendation = engine.recommend(market.pricing_request(room, stay_date, DEMO_AS_OF))
    report = run_backtest(config, BACKTEST_START, BACKTEST_END)
    for path in (
        plot_backtest(report, out / "backtest-revenue.png"),
        plot_recommendation(recommendation, room.name, out / "price-explained.png"),
    ):
        console.print(f"wrote {path}")


@app.command()
def rules(config_path: ConfigOption = None) -> None:
    """Show which pricing rules are active and their version."""
    from staypricer.rule_engine import FACTORS, PricingRules

    config = load_config(config_path)
    loaded = PricingRules.load(config.pricing.rules_file)
    console.print(f"source:  {loaded.source}")
    console.print(f"version: {loaded.version}")
    console.print(f"sha256:  {loaded.sha256}")
    console.print("factors: " + ", ".join(name for name, _ in FACTORS))


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Bind address.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port.")] = 8000,
    db: DbOption = Path("staypricer.db"),
    config_path: ConfigOption = None,
) -> None:
    """Run the HTTP API (interactive docs at /docs)."""
    import uvicorn

    from staypricer.api import create_app

    uvicorn.run(create_app(config_path, db), host=host, port=port)
