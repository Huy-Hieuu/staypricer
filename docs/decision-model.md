# The decision model

This page explains how staypricer turns a few observable signals into a nightly price, and how the backtest measures whether that price earns more than a fixed one.

## Signals

For one room type and one stay night, priced on a given day, the engine looks at:

| Signal | Where it comes from |
| --- | --- |
| Month, day of week | The stay date |
| Holiday context | `holidays` package for the property's country (Vietnam: Tet, 30/4, 1/5, 2/9, ...) |
| Occupancy | Rooms already sold / rooms of that type |
| Booking pace | Rooms sold vs rooms a normal year would have sold by now (from the forecast) |
| Lead time | Days between the pricing day and the stay night |
| Competitor median | Median price of comparable nearby properties, if known |

A stay date means the night that starts on that date.
A holiday night counts as a holiday only when the next morning is also a day off, because that is when guests stay over.
The night before a holiday is its own category (`holiday_eve`): it starts the long weekend.
The last night of a holiday is a normal night, because guests travel home.

## Rules

The rules are a [GoRules](https://gorules.io) JDM decision graph in `src/staypricer/rules/pricing_rules.jdm.json`, run by the open-source ZEN engine.
The graph is a chain of decision tables, one per factor, each with first-hit rows and a default row:

```mermaid
flowchart LR
    R[Request] --> S[Season] --> W[Weekday] --> H[Holidays] --> O[Occupancy]
    O --> P[Booking pace] --> L[Lead time] --> M[Market position] --> C[Competitors] --> X[Response]
```

Each table returns a multiplier and a reason.
`Market position` computes the price so far and its gap to the competitor median, and `Competitors` moves half of the gap, capped at -15% / +20%.

The engine multiplies the factors in order.
Because each factor applies to the price the previous ones produced, its contribution in money is the difference before and after it, and the contributions add up exactly:

$$
p_0 = \text{base}, \qquad p_k = p_{k-1} \cdot m_k, \qquad \text{contribution}_k = p_k - p_{k-1}
$$

## Guardrails and rounding

After the factors, the owner's limits apply in this order:

1. **Max daily change**: the new price stays within ±`max_daily_change` of the price currently published for that night.
   A night with no published price yet is not limited.
2. **Floor and ceiling**: hard limits per room type.
3. **Rounding** to `round_to` (10,000 VND by default), without leaving the allowed range, so rounding never breaks a limit.

Both show up in the explanation as their own steps, so the total still adds up.

## Approval

A recommendation is auto-applied when it moves the published price by at most `auto_apply_band` (10% by default).
Everything else waits for the owner, who can approve it, override it with their own price, or reject it and keep the current price.
Every recommendation and decision is stored in SQLite with the full explanation and the rules version (`<declared version>+<sha256 prefix>`), so any past price can be traced back to the exact rules that produced it.

## Forecast

`SeasonalBaselineForecaster` learns from a booking history:

* expected final occupancy by room type, month and weekday on normal nights, and by holiday kind on holiday nights;
* the booking curve: the share of bookings that are usually made more than N days before arrival.

Pace is `rooms booked / (expected occupancy x booked share at this lead time x rooms)`.
With less than one room of expected pickup there is no signal yet, so pace stays neutral unless two or more rooms are already sold.

The engine only depends on the `DemandForecaster` protocol (`expected_occupancy`, `booked_share`), so a gradient-boosted or Bayesian model can replace the baseline without touching the rules.

## Backtest

The synthetic market is an explicit model of guests:

* requests per night are Poisson, with a mean driven by season, weekday and holidays, plus night-to-night noise;
* requests arrive over a 60-day window, earlier for holidays;
* each guest has a willingness to pay drawn log-normally around the competitor median, and books if the price is at or below it and a room is free.

Requests are generated from a fixed seed per night, so the static and dynamic policies face exactly the same guests (common random numbers).
The forecast is fitted on the previous year sold at the static price, which is the history a real owner would have.
The dynamic policy reprices each night at 60, 30, 14, 7, 3 and 1 days out and auto-applies every recommendation.

Known simplifications, kept on purpose for the MVP:

* one-night stays, no cancellations or no-shows;
* competitors do not react to our price;
* guests compare our price only with their own willingness to pay, not with each other.
