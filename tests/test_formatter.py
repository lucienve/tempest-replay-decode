"""Unit tests for tempest_replay.formatter."""

import csv
import io
import json
import pathlib
import zipfile
from typing import Any

import tempest_replay.formatter

_SAMPLES_DIR: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent / "samples"


def _load_sample_json() -> dict[str, Any]:
    """Load the sample Replay JSON payload from samples/data.json."""
    return dict(json.loads((_SAMPLES_DIR / "data.json").read_text(encoding="utf-8")))


def test_format_sample_payload_and_negative_temperatures() -> None:
    """Sample payload preserves negative numbers, Dingmans Ferry fallback, and ZIP."""
    payload: dict[str, Any] = _load_sample_json()
    formatted: tempest_replay.formatter.FormattedReplay = (
        tempest_replay.formatter.format_replay(payload)
    )

    assert formatted.station.display_name == "Dingmans Ferry, PA"
    assert formatted.station.name_from_location is True
    assert formatted.station.units.temp == "°F"
    assert formatted.station.units.precip == "in"
    assert formatted.station.units.sunshine == "kWh/m²"
    assert formatted.filename == "tempest-replay-2026-dingmans-ferry-pa.zip"
    assert len(formatted.monthly_rows) == 11

    summary_csv: str = tempest_replay.formatter.render_summary_csv(
        formatted.summary_rows
    )
    parsed_summary: list[list[str]] = list(csv.reader(io.StringIO(summary_csv)))
    assert tuple(parsed_summary[0]) == tempest_replay.formatter.SUMMARY_HEADERS

    coldest_rows: list[list[str]] = [
        row for row in parsed_summary if row[0] == "temperature" and row[1] == "coldest"
    ]
    assert len(coldest_rows) == 1
    assert coldest_rows[0][2] == "-10"

    high_rows: list[list[str]] = [
        row
        for row in parsed_summary
        if row[0] == "temperature" and row[1] == "most_common_high"
    ]
    low_rows: list[list[str]] = [
        row
        for row in parsed_summary
        if row[0] == "temperature" and row[1] == "most_common_low"
    ]
    assert high_rows[0][2] == "85"
    assert high_rows[0][3] == "days"
    assert low_rows[0][2] == "81"
    assert low_rows[0][3] == "nights"

    spring_rows: list[list[str]] = [
        row
        for row in parsed_summary
        if row[0] == "growing_season" and row[1] == "last_spring_freeze"
    ]
    assert spring_rows[0][2] == ""
    assert spring_rows[0][4] == "2026-04-21"

    archive_bytes: bytes = tempest_replay.formatter.build_zip_archive(
        payload, formatted
    )
    with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as archive:
        names: list[str] = archive.namelist()
        assert names == ["replay.json", "summary.csv", "monthly_temperature.csv"]
        assert json.loads(archive.read("replay.json").decode("utf-8")) == payload


def test_format_metric_station_standouts_and_disabled_cards() -> None:
    """Metric units, standout variants, flags, and disabled cards render properly."""
    payload: dict[str, Any] = {
        "year": 2026,
        "period": {"start": "2026-01-01", "end": "2026-11-30"},
        "station": {
            "name": "Alpine Ridge / North!",
            "location": {"place": "Zermatt", "metro": None},
            "online_since": "2023-05-01",
        },
        "units": {"temp": "c", "precip": "mm", "sunshine": "kWh/m²"},
        "cards": {
            "temperature": {
                "enabled": True,
                "sections": {
                    "extremes": {
                        "coldest": {
                            "value": -25,
                            "date": "2026-01-12",
                            "at_sensor_floor": True,
                        }
                    },
                    "monthly": [
                        {
                            "month": "2026-01",
                            "avg_high": -4,
                            "avg_low": -12,
                            "avg": -8,
                            "days": 31,
                        },
                        {
                            "month": "2026-02",
                            "avg_high": None,
                            "avg_low": None,
                            "avg": None,
                            "days": 0,
                        },
                    ],
                },
            },
            "rain_standout": {
                "enabled": True,
                "sections": {
                    "highlight": {
                        "metric": "wettest_nc_mm",
                        "value": 88,
                        "top_pct": 5,
                        "compared_with": "Switzerland",
                        "scope": "country",
                        "value_differs_from_ranked": True,
                    }
                },
            },
            "lightning": {"enabled": False, "sections": {"strikes": {"count": 99}}},
            "growing_season": {
                "enabled": True,
                "sections": {
                    "frost_free_days": {
                        "days": 120,
                        "still_counting": True,
                        "from_jan1": True,
                        "approximate": True,
                    }
                },
            },
        },
    }

    formatted: tempest_replay.formatter.FormattedReplay = (
        tempest_replay.formatter.format_replay(payload)
    )
    assert formatted.station.display_name == "Alpine Ridge / North!"
    assert formatted.station.name_from_location is False
    assert formatted.filename == "tempest-replay-2026-alpine-ridge-north.zip"

    monthly_csv: str = tempest_replay.formatter.render_monthly_csv(
        formatted.monthly_rows
    )
    monthly_rows: list[list[str]] = list(csv.reader(io.StringIO(monthly_csv)))
    assert monthly_rows[1] == ["2026-01", "-4", "-12", "-8", "31", "°C"]
    assert monthly_rows[2] == ["2026-02", "", "", "", "0", "°C"]

    metrics_by_name: dict[tuple[str, str], tempest_replay.formatter.SummaryRow] = {
        (row.section, row.metric): row for row in formatted.summary_rows
    }
    assert ("lightning", "strikes") not in metrics_by_name
    assert (
        metrics_by_name[("temperature", "coldest")].notes
        == "at sensor floor (or colder)"
    )
    assert (
        "display value differs from ranked metric"
        in metrics_by_name[("rain_standout", "standout_wettest_nc_mm")].notes
    )
    assert (
        metrics_by_name[("growing_season", "frost_free_days")].notes
        == "still_counting, from_jan1, approximate"
    )


def test_sanitize_csv_cell_protects_formulas_but_keeps_negative_numbers() -> None:
    """Formula strings are neutralized while negative numbers remain untouched."""
    assert tempest_replay.formatter.sanitize_csv_cell(-10) == -10
    assert tempest_replay.formatter.sanitize_csv_cell(-3.5) == -3.5
    assert tempest_replay.formatter.sanitize_csv_cell("-10") == "-10"
    assert tempest_replay.formatter.sanitize_csv_cell("=CMD()") == "'=CMD()"
    assert tempest_replay.formatter.sanitize_csv_cell("+SUM(1,2)") == "'+SUM(1,2)"
    assert tempest_replay.formatter.sanitize_csv_cell("-1+1") == "'-1+1"
    assert tempest_replay.formatter.sanitize_csv_cell("@SUM(1)") == "'@SUM(1)"
    assert tempest_replay.formatter.sanitize_csv_cell("\tbad") == "'\tbad"
    assert tempest_replay.formatter.sanitize_csv_cell("\n=1+1") == "'\n=1+1"
    assert tempest_replay.formatter.sanitize_csv_cell(" \r=1+1") == "' \r=1+1"
    assert tempest_replay.formatter.sanitize_csv_cell("  =1+1") == "'  =1+1"
    assert tempest_replay.formatter.sanitize_csv_cell("Dingmans Ferry, PA") == (
        "Dingmans Ferry, PA"
    )


def test_zip_omits_monthly_csv_when_absent_and_sanitizes_empty_slug() -> None:
    """ZIP omits monthly_temperature.csv when absent and falls back to 'station'."""
    payload: dict[str, Any] = {
        "year": 2026,
        "station": {"name": "!!!", "location": {}},
        "cards": {
            "cover": {"enabled": True, "sections": {"observations": {"count": 1}}}
        },
    }
    formatted: tempest_replay.formatter.FormattedReplay = (
        tempest_replay.formatter.format_replay(payload)
    )
    assert formatted.filename == "tempest-replay-2026-station.zip"
    assert not formatted.monthly_rows

    archive_bytes: bytes = tempest_replay.formatter.build_zip_archive(
        payload, formatted
    )
    with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as archive:
        assert archive.namelist() == ["replay.json", "summary.csv"]
