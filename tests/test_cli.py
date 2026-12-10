from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from staypricer.cli import app

runner = CliRunner()
HOLIDAY = ["--date", "2026-04-30", "--as-of", "2026-04-20", "--room-type", "standard"]


def test_rules_command() -> None:
    result = runner.invoke(app, ["rules"])
    assert result.exit_code == 0, result.output
    assert "2026.12.0+" in result.output


def test_recommend_json_with_explicit_signals() -> None:
    result = runner.invoke(
        app, ["recommend", *HOLIDAY, "--booked", "2", "--competitor", "900000", "--json"]
    )
    assert result.exit_code == 0, result.output
    [recommendation] = json.loads(result.output)
    assert recommendation["room_type"] == "standard"
    assert recommendation["signals"]["competitor_median"] == 900_000
    total = sum(step["amount"] for step in recommendation["steps"])
    assert recommendation["base_rate"] + total == recommendation["price"]


def test_recommend_with_sample_market_explains() -> None:
    result = runner.invoke(app, ["recommend", *HOLIDAY])
    assert result.exit_code == 0, result.output
    assert "synthetic sample market" in result.output
    assert "Holidays" in result.output


def test_recommend_from_market_csv(tmp_path: Path) -> None:
    market = tmp_path / "market.csv"
    market.write_text(
        "stay_date,room_type,rooms_booked,competitor_median,current_price\n"
        "2026-04-30,standard,3,1000000,650000\n"
        "2026-05-01,family,1,,\n",
        encoding="utf-8",
    )
    result = runner.invoke(
        app, ["recommend", "--market", str(market), "--as-of", "2026-04-20", "--json"]
    )
    assert result.exit_code == 0, result.output
    rows = json.loads(result.output)
    assert [row["room_type"] for row in rows] == ["standard", "family"]
    assert rows[1]["current_price"] is None


def test_record_then_approve(tmp_path: Path) -> None:
    db = str(tmp_path / "decisions.db")
    recorded = runner.invoke(
        app, ["recommend", *HOLIDAY, "--booked", "6", "--current", "650000", "--record", "--db", db]
    )
    assert recorded.exit_code == 0, recorded.output
    assert "Waiting for approval: 1" in recorded.output

    pending = runner.invoke(app, ["pending", "--db", db])
    assert pending.exit_code == 0, pending.output

    approved = runner.invoke(app, ["approve", "1", "--db", db, "--note", "holiday"])
    assert approved.exit_code == 0, approved.output
    assert "approved" in approved.output

    again = runner.invoke(app, ["approve", "1", "--db", db])
    assert again.exit_code == 1
    assert "already approved" in again.output


def test_stay_before_pricing_date_fails_cleanly() -> None:
    result = runner.invoke(
        app, ["recommend", "--date", "2026-04-01", "--as-of", "2026-04-20", "--booked", "0"]
    )
    assert result.exit_code == 1
    assert "before as-of" in result.output


def test_demo_runs_end_to_end() -> None:
    result = runner.invoke(app, ["demo"])
    assert result.exit_code == 0, result.output
    assert "Seaside Homestay" in result.output
    assert "RevPAR" in result.output
