"""Read today's market snapshot (bookings, competitor prices, current prices) from a CSV."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from staypricer.models import PricingRequest

COLUMNS = ("stay_date", "room_type", "rooms_booked", "competitor_median", "current_price")


def load_market_csv(path: str | Path, as_of: date) -> list[PricingRequest]:
    """One pricing request per row.

    Columns: stay_date, room_type, rooms_booked, competitor_median, current_price.
    The last two may be empty when unknown.
    """
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in COLUMNS if column not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
        return [
            PricingRequest(
                room_type=row["room_type"],
                stay_date=date.fromisoformat(row["stay_date"]),
                as_of=as_of,
                rooms_booked=int(row["rooms_booked"] or 0),
                competitor_median=int(row["competitor_median"])
                if row["competitor_median"]
                else None,
                current_price=int(row["current_price"]) if row["current_price"] else None,
            )
            for row in reader
        ]
