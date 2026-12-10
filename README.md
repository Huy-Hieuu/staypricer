# staypricer

[![CI](https://github.com/Huy-Hieuu/staypricer/actions/workflows/ci.yml/badge.svg)](https://github.com/Huy-Hieuu/staypricer/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)

**Dynamic nightly rates for small hotels and homestays, with a reason for every dong.**

Small properties usually charge one price all year, or change it by gut feeling the night before.
staypricer recommends a price for every room and night from the signals an owner already watches: season, weekends, public holidays including Tet, how full the night is, how fast it is selling, how close it is, and what the neighbours charge.
Every price comes with a step-by-step explanation, the owner's limits always win, and nothing changes without a recorded decision.

On a year of synthetic demand for a fictional 10-room homestay in Vung Tau, it earns **+13.5% room revenue** over a fixed price, facing exactly the same guests.

<p align="center">
  <img src="docs/images/backtest-revenue.png" alt="Monthly room revenue in 2026: staypricer beats the static price in every month" width="800">
</p>

<p align="center">
  <img src="docs/images/price-explained.png" alt="Waterfall explaining how a 650,000 VND base rate becomes 810,000 VND on a holiday night" width="800">
</p>

## Features

* **Demand-aware pricing**: season, weekday, Vietnamese public holidays (Tet, Hung Kings, 30/4, 1/5, 2/9 via [`holidays`](https://pypi.org/project/holidays/)), occupancy, booking pace, lead time and competitor median.
* **Rules as data**: the factors live in a versioned [GoRules](https://gorules.io) JDM decision graph, evaluated by the open-source [ZEN engine](https://github.com/gorules/zen).
  Edit them in a visual editor, review them in a pull request.
* **Explainable**: every recommendation is a waterfall from the base rate to the final price; the steps always add up exactly.
* **Owner guardrails**: floor, ceiling and maximum change per day for every room type, applied after the rules and before rounding.
* **Approval flow**: small changes auto-apply within a band (10% by default); bigger ones wait for the owner to approve, override or reject.
  Every decision is stored with its explanation and the exact rules version.
* **Forecast behind an interface**: a seasonal baseline learns expected occupancy and the booking curve from past bookings; any model that implements two methods can replace it.
* **Backtest**: dynamic vs static pricing on revenue, ADR, occupancy and RevPAR over a simulated year.
* **CLI and REST API**: `staypricer` for the terminal, a FastAPI service with OpenAPI docs for everything else.
* **Synthetic data only**: the sample property, bookings and competitor prices are generated; there is no real customer data anywhere.

## How it works

```mermaid
flowchart LR
    subgraph Signals
        CAL[Stay date<br/>season, weekday, holidays]
        BOOK[Rooms booked<br/>occupancy]
        FC[Forecast<br/>expected pickup]
        COMP[Competitor median]
    end
    BOOK --> PACE[Booking pace]
    FC --> PACE
    CAL --> ZEN
    BOOK --> ZEN
    PACE --> ZEN
    COMP --> ZEN
    ZEN["ZEN decision graph<br/>pricing_rules.jdm.json<br/>one multiplier + reason per factor"] --> WF[Waterfall<br/>base rate x factors]
    WF --> G["Guardrails<br/>max daily change, floor, ceiling"]
    G --> RND[Rounding]
    RND --> REC[Recommendation<br/>price + explanation + rules version]
    REC -->|change within band| AUTO[Auto-applied]
    REC -->|bigger change| OWNER{Owner}
    OWNER --> APP[Approved]
    OWNER --> OVR[Overridden]
    OWNER --> REJ[Rejected]
    AUTO --> LOG[(Decision log<br/>SQLite)]
    APP --> LOG
    OVR --> LOG
    REJ --> LOG
```

The model is explained in detail, with the formulas and the simulation behind the backtest, in [docs/decision-model.md](docs/decision-model.md).

## Quickstart

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it fetches Python 3.12 for you if needed).

```bash
git clone https://github.com/Huy-Hieuu/staypricer.git
cd staypricer
uv run staypricer demo
```

That prices the next 10 nights of the sample homestay around the 30/4 and 1/5 holidays, explains one of them, and runs the full-year backtest:

```text
Standard Double
┏━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━┓
┃ Night      ┃ Holiday                          ┃ Booked ┃    Market ┃ Current ┃ Recommended ┃ Change ┃ Decision       ┃
┡━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━┩
│ Fri 24 Apr │                                  │    2/6 │   780,000 │ 650,000 │     760,000 │ +16.9% │ needs approval │
│ Sat 25 Apr │ Eve of Hung Kings' Commemoration │    6/6 │   990,000 │ 650,000 │     810,000 │ +24.6% │ needs approval │
│            │ Day                              │        │           │         │             │        │                │
│ Sun 26 Apr │ Hung Kings' Commemoration Day    │    6/6 │   830,000 │ 650,000 │     810,000 │ +24.6% │ needs approval │
│ Mon 27 Apr │                                  │    1/6 │   750,000 │ 650,000 │     690,000 │  +6.2% │ auto-applied   │
│ Tue 28 Apr │                                  │    1/6 │   580,000 │ 650,000 │     600,000 │  -7.7% │ auto-applied   │
│ Wed 29 Apr │ Eve of Liberation                │    5/6 │   810,000 │ 650,000 │     810,000 │ +24.6% │ needs approval │
│            │ Day/Reunification Day            │        │           │         │             │        │                │
│ Thu 30 Apr │ Liberation Day/Reunification Day │    6/6 │   940,000 │ 650,000 │     810,000 │ +24.6% │ needs approval │
│ Fri 01 May │ International Labor Day          │    6/6 │ 1,020,000 │ 650,000 │     810,000 │ +24.6% │ needs approval │
│ Sat 02 May │                                  │    1/6 │   690,000 │ 650,000 │     710,000 │  +9.2% │ auto-applied   │
│ Sun 03 May │                                  │    0/6 │   540,000 │ 650,000 │     570,000 │ -12.3% │ needs approval │
└────────────┴──────────────────────────────────┴────────┴───────────┴─────────┴─────────────┴────────┴────────────────┘
...
╭─ Standard Double, Thu 30 Apr 2026: 810,000 VND ──────────────────────────────────────────────────────────────────────╮
│ Step             x    Change      Price  Why                                                                         │
│ Base rate                       650,000  Owner's normal price                                                        │
│ Season        1.10   +65,000    715,000  Dry season: peak beach weather (April)                                      │
│ Day of week   0.92   -57,200    657,800  Weeknight (Thursday)                                                        │
│ Holidays      1.30  +197,340    855,140  Public holiday night (Liberation Day/Reunification Day)                     │
│ Occupancy     1.12  +102,617    957,757  Almost full: few rooms left (6/6 rooms booked)                              │
│ Booking pace  1.10   +95,775  1,053,532  Bookings far ahead of forecast (6 booked vs 2.3 expected by now)            │
│ Lead time     1.00         0  1,053,532  Normal booking window (10 days before arrival)                              │
│ Competitors   0.95   -56,766    996,766  Above market median: move halfway down (median 940,000 vs 1,053,532)        │
│ Owner limits        -184,266    812,500  Capped at +25% vs current 650,000                                           │
│ Rounding              -2,500    810,000  Rounded to the nearest 10,000                                               │
╰─────────────────────────────────────────────────────────────────────── priced 2026-04-20 · rules 2026.12.0+24a1690c ─╯
```

The holiday nights sold out at the flat 650,000: the rules would ask about 1,050,000, but the owner allows at most +25% per day, so the recommendation stops at 810,000 and waits for approval.

`make demo` does the same thing.
Run `make` to see the other shortcuts (`install`, `test`, `lint`, `serve`, `charts`, `docker`).

<details>
<summary>Without uv (plain pip)</summary>

```bash
git clone https://github.com/Huy-Hieuu/staypricer.git
cd staypricer
python3.12 -m venv .venv
source .venv/bin/activate
pip install .
staypricer demo
```

</details>

### Docker

```bash
docker build -t staypricer .
docker run --rm -p 8000:8000 -v staypricer-data:/data staypricer   # API on http://127.0.0.1:8000/docs
docker run --rm staypricer staypricer demo                         # or the CLI demo
```

## Using the CLI

```bash
# Price a long weekend: 30/8 is the eve of the 2/9 holidays
uv run staypricer recommend --date 2026-08-30 --nights 4 --as-of 2026-08-15

# Price one night with your own numbers and see why
uv run staypricer recommend -d 2026-04-30 --as-of 2026-04-20 -r standard \
  --booked 4 --competitor 900000 --current 650000 --explain

# Price a whole snapshot exported from your booking sheet
uv run staypricer recommend --market examples/market_snapshot.csv --as-of 2026-04-20

# Record recommendations, then work through the queue
uv run staypricer recommend --market examples/market_snapshot.csv --as-of 2026-04-20 --record
uv run staypricer pending                       # the queue, with ids
uv run staypricer approve <id> --note "long weekend"
uv run staypricer override <id> --price 790000 --note "regular guests"
uv run staypricer reject <id>
uv run staypricer decisions                     # the full log

# Backtest another year or seed, as a table or JSON
uv run staypricer backtest --start 2026-06-01 --end 2026-08-31 --seed 11 --json
```

Without `--booked`, `--competitor` and `--current`, the CLI uses the synthetic sample market, so every command works out of the box.
Every command takes `--help`.

## Using the API

```bash
uv run staypricer serve   # interactive docs at http://127.0.0.1:8000/docs
```

| Method and path | What it does |
| --- | --- |
| `GET /health`, `GET /rules`, `GET /room-types` | Service, rules version and room setup |
| `POST /quote` | Price one night, store nothing |
| `POST /recommendations` | Price one night and record it (`auto_applied` or `pending`) |
| `GET /recommendations?status=pending` | The approval queue |
| `GET /recommendations/{id}` | One recommendation with its explanation and decision |
| `POST /recommendations/{id}/approve` | Accept the recommended price |
| `POST /recommendations/{id}/override` | Use the owner's price instead (`{"price": 790000}`) |
| `POST /recommendations/{id}/reject` | Keep the current price |

Quote a holiday night with 4 of 6 rooms sold, nearby homestays at 900,000 and the night currently on sale at 650,000:

```bash
curl -s -X POST http://127.0.0.1:8000/quote \
  -H 'content-type: application/json' \
  -d '{"room_type": "standard", "stay_date": "2026-04-30", "as_of": "2026-04-20",
       "rooms_booked": 4, "competitor_median": 900000, "current_price": 650000}'
```

<details>
<summary>Response</summary>

```json
{
  "property_id": "seaside-homestay",
  "room_type": "standard",
  "stay_date": "2026-04-30",
  "as_of": "2026-04-20",
  "lead_days": 10,
  "currency": "VND",
  "base_rate": 650000,
  "price": 810000,
  "current_price": 650000,
  "change_pct": 24.6,
  "steps": [
    {
      "factor": "season",
      "label": "Season",
      "multiplier": 1.1,
      "amount": 65000,
      "price_after": 715000,
      "reason": "Dry season: peak beach weather (April)"
    },
    {
      "factor": "weekday",
      "label": "Day of week",
      "multiplier": 0.92,
      "amount": -57200,
      "price_after": 657800,
      "reason": "Weeknight (Thursday)"
    },
    {
      "factor": "event",
      "label": "Holidays",
      "multiplier": 1.3,
      "amount": 197340,
      "price_after": 855140,
      "reason": "Public holiday night (Liberation Day/Reunification Day)"
    },
    {
      "factor": "occupancy",
      "label": "Occupancy",
      "multiplier": 1.05,
      "amount": 42757,
      "price_after": 897897,
      "reason": "Filling up (4/6 rooms booked)"
    },
    {
      "factor": "pace",
      "label": "Booking pace",
      "multiplier": 1.1,
      "amount": 89790,
      "price_after": 987687,
      "reason": "Bookings far ahead of forecast (4 booked vs 2.3 expected by now)"
    },
    {
      "factor": "lead_time",
      "label": "Lead time",
      "multiplier": 1.0,
      "amount": 0,
      "price_after": 987687,
      "reason": "Normal booking window (10 days before arrival)"
    },
    {
      "factor": "competitor",
      "label": "Competitors",
      "multiplier": 0.9556,
      "amount": -43844,
      "price_after": 943843,
      "reason": "Above market median: move halfway down (median 900,000 vs 987,687)"
    },
    {
      "factor": "guardrails",
      "label": "Owner limits",
      "multiplier": null,
      "amount": -131343,
      "price_after": 812500,
      "reason": "Capped at +25% vs current 650,000"
    },
    {
      "factor": "rounding",
      "label": "Rounding",
      "multiplier": null,
      "amount": -2500,
      "price_after": 810000,
      "reason": "Rounded to the nearest 10,000"
    }
  ],
  "signals": {
    "event": "holiday",
    "event_name": "Liberation Day/Reunification Day",
    "occupancy": 0.667,
    "expected_occupancy": 0.875,
    "expected_rooms_booked_by_now": 2.3,
    "pace": 1.737,
    "competitor_median": 900000
  },
  "rules_version": "2026.12.0+24a1690c"
}
```

</details>

Send the same body to `POST /recommendations` and it is recorded as `"status": "pending"`, because +24.6% is outside the 10% auto-apply band.
The owner then decides:

```bash
curl -s -X POST http://127.0.0.1:8000/recommendations/1/override \
  -H 'content-type: application/json' -d '{"price": 790000, "note": "regulars"}'
```

```json
{
  "id": 1,
  "status": "overridden",
  "final_price": 790000,
  "created_at": "2026-12-10T06:12:38Z",
  "decided_at": "2026-12-10T06:12:38Z",
  "decided_by": "owner",
  "note": "regulars",
  "recommendation": { "...": "the full recommendation above" }
}
```

## Editing the pricing rules

The rules are one file: [`src/staypricer/rules/pricing_rules.jdm.json`](src/staypricer/rules/pricing_rules.jdm.json).
It is a GoRules JDM decision graph: a chain of decision tables, one per factor, each returning a multiplier and the reason shown to the owner.

1. Open the free visual editor at [editor.gorules.io](https://editor.gorules.io) and open the file (or drag it in).
2. Change a table, for example the weekend uplift in **Weekday** or the Tet multiplier in **Holidays**, or add a row.
3. Bump `rules_version` in the **Market position** node, for example `'2026.12.0'` to `'2027.01.0'`.
4. Download the graph and save it over the file (or anywhere else and point `pricing.rules_file` in your property TOML at it).
5. Check it:

```bash
uv run staypricer rules                                   # version + factors
uv run staypricer recommend -d 2026-04-30 --as-of 2026-04-20 -r standard --explain
uv run staypricer backtest                                # did revenue go up or down?
make test
```

The version every price carries is `<declared version>+<sha256 prefix of the file>`, so even an edit without a version bump is traceable in the decision log.
Each table needs a default (last) row: the engine refuses to price with a factor missing, instead of silently treating it as 1.0.

### Your own property

Copy [`src/staypricer/data/seaside_homestay.toml`](src/staypricer/data/seaside_homestay.toml), set your rooms, base rates, floors, ceilings and country, and pass it with `--config my_hotel.toml` (or `STAYPRICER_CONFIG`).
`--history bookings.csv` fits the forecast on your past bookings (`stay_date,room_type,lead_days,price`, see [`examples/bookings_history.csv`](examples/bookings_history.csv) for the format).

## Backtest results

`uv run staypricer backtest` simulates 2026 for the sample homestay.
The same seeded guests (arrival day, willingness to pay) face both policies; the static policy charges the base rate every night, staypricer reprices each night 60, 30, 14, 7, 3 and 1 days out and auto-applies every recommendation within the owner's limits.
The forecast is fitted on 2025 sold at the static price, the history a real owner would have.

```text
Backtest: Seaside Homestay, 2026-01-01 to 2026-12-31
┏━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━┓
┃ Metric           ┃  Static price ┃    staypricer ┃ Change ┃
┡━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━┩
│ Revenue          │ 1,817,300,000 │ 2,061,980,000 │ +13.5% │
│ Room-nights sold │         2,206 │         2,315 │  +4.9% │
│ Occupancy        │         60.4% │         63.4% │  +4.9% │
│ ADR              │       823,799 │       890,704 │  +8.1% │
│ RevPAR           │       497,890 │       564,926 │ +13.5% │
└──────────────────┴───────────────┴───────────────┴────────┘
10 rooms · synthetic demand · same guests for both policies
```

Revenue is higher in all 12 months.
The gain comes from both sides: higher prices on peak and holiday nights (ADR +8.1%), and discounts that fill rooms in the rainy season (September to November occupancy rises from 35% to 49%).

This is a simulation with a simple guest model, not a promise of revenue.
Its assumptions are listed in [docs/decision-model.md](docs/decision-model.md#backtest).

## Project layout

```text
src/staypricer/
├── rules/pricing_rules.jdm.json   # the versioned ZEN decision graph
├── data/seaside_homestay.toml     # sample property: rooms, base rates, limits
├── rule_engine.py                 # loads and evaluates the decision graph
├── engine.py                      # signals -> rules -> guardrails -> rounding -> explanation
├── calendar_features.py           # season, weekday, holiday and Tet context
├── forecast.py                    # DemandForecaster protocol + seasonal baseline
├── approval.py                    # auto-apply band, owner decisions, SQLite log
├── synthetic.py                   # synthetic market: guests, bookings, competitors
├── backtest.py                    # dynamic vs static on revenue, ADR, occupancy, RevPAR
├── market_csv.py                  # CSV snapshot input
├── charts.py                      # README charts (optional matplotlib extra)
├── api.py                         # FastAPI service
└── cli.py                         # Typer CLI
tests/                             # pytest suite, run in CI on Python 3.12 and 3.13
examples/                          # CSV formats for snapshots and booking history
docs/                              # decision model notes and README images
```

## Development

```bash
make install   # uv sync with dev tools
make test      # pytest with coverage
make lint      # ruff check, ruff format --check, mypy --strict
make charts    # redraw docs/images (the README images are produced by CI)
```

CI runs lint, type checks and tests on Python 3.12 and 3.13, the quickstart, a Docker smoke test, and regenerates the README charts and outputs as a downloadable artifact.

## Roadmap

The MVP is the pricing core.
Out of scope for now, in rough order:

- [ ] Web dashboard for the owner (calendar view, one-tap approve)
- [ ] User accounts and multi-property support
- [ ] Payments and billing
- [ ] OTA and channel manager integrations (push rates to Booking.com, Agoda, Airbnb)
- [ ] Competitor rate scraping (today the competitor median is an input)
- [ ] Production deployment (hosting, backups, monitoring)

Ideas beyond that: multi-night stays and length-of-stay pricing, cancellations, a learned forecast model, and A/B testing rule versions.

## License

[MIT](LICENSE)
