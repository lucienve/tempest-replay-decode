"""Format decoded Tempest Weather Replay JSON into previews, CSVs, and ZIPs."""

import csv
import dataclasses
import io
import json
import re
import zipfile
from typing import Any

_NUMERIC_LITERAL_RE: re.Pattern[str] = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_NON_SLUG_RE: re.Pattern[str] = re.compile(r"[^a-z0-9]+")

SUMMARY_HEADERS: tuple[str, ...] = (
    "section",
    "metric",
    "value",
    "unit",
    "date_start",
    "date_end",
    "notes",
)

MONTHLY_HEADERS: tuple[str, ...] = (
    "month",
    "avg_high",
    "avg_low",
    "avg",
    "days",
    "unit",
)

_STANDOUT_METRIC_SPECS: dict[str, tuple[str, str]] = {
    "hottest": ("Hottest day", "temp"),
    "hot_days": ("Hot days", "days"),
    "coldest": ("Coldest night", "temp"),
    "freeze_nights": ("Freezing nights", "nights"),
    "freeze_nights_strict": ("Freezing nights (strict)", "nights"),
    "year_range": ("Temperature range", "temp"),
    "rain_total": ("Total rainfall", "precip"),
    "rainy_days": ("Rainy days", "days"),
    "wettest_day": ("Wettest day", "precip"),
    "wettest_nc_mm": ("Wettest day", "precip"),
}


@dataclasses.dataclass(frozen=True)
class StationLocation:
    """Station name and geographic metadata."""

    station_name: str | None
    place: str | None
    metro: str | None
    online_since: str | None


@dataclasses.dataclass(frozen=True)
class StationPeriod:
    """Reporting period metadata."""

    start: str | None
    end: str | None
    data_start_date: str | None


@dataclasses.dataclass(frozen=True)
class StationUnits:
    """Display unit labels preserved from Tempest."""

    temp: str
    precip: str
    sunshine: str


@dataclasses.dataclass(frozen=True)
class StationObservations:
    """Observation totals from the cover card."""

    count: int | None
    days_reporting: int | None


@dataclasses.dataclass(frozen=True)
class StationInfo:
    """Station confirmation metadata extracted from a Replay payload."""

    display_name: str
    name_from_location: bool
    year: int | None
    location: StationLocation
    period: StationPeriod
    units: StationUnits
    observations: StationObservations


@dataclasses.dataclass(frozen=True)
class SummaryRow:
    """One row of the tall/tidy summary.csv table."""

    section: str
    metric: str
    value: int | float | str | None
    unit: str = ""
    date_start: str = ""
    date_end: str = ""
    notes: str = ""


@dataclasses.dataclass(frozen=True)
class MonthlyTemperatureRow:
    """One row of the monthly_temperature.csv table."""

    month: str
    avg_high: int | float | None
    avg_low: int | float | None
    avg: int | float | None
    days: int | None
    unit: str


@dataclasses.dataclass(frozen=True)
class FormattedReplay:
    """Complete formatted representation of a Tempest Replay payload."""

    station: StationInfo
    filename: str
    summary_rows: list[SummaryRow]
    monthly_rows: list[MonthlyTemperatureRow]


def _clean_text(value: Any) -> str | None:
    """Return a trimmed non-empty string, or None."""
    if not isinstance(value, str):
        return None
    stripped: str = value.strip()
    return stripped or None


def _as_dict(value: Any) -> dict[str, Any]:
    """Return value if it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def _as_number(value: Any) -> int | float | None:
    """Return int or float (excluding bool), otherwise None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _as_int(value: Any) -> int | None:
    """Return int (excluding bool), otherwise None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _card_sections(payload: dict[str, Any], card_key: str) -> dict[str, Any] | None:
    """Return enabled card sections dict for card_key, matching replay.js rules."""
    cards: dict[str, Any] = _as_dict(payload.get("cards"))
    card: Any = cards.get(card_key)
    if not isinstance(card, dict) or card.get("enabled") is False:
        return None
    sections: Any = card.get("sections")
    return sections if isinstance(sections, dict) else None


def normalize_temp_unit(raw_unit: Any) -> str:
    """Normalize temperature unit label without converting numeric values."""
    text: str | None = _clean_text(raw_unit)
    if text is None:
        return "°F"
    lowered: str = text.lower()
    if lowered == "f":
        return "°F"
    if lowered == "c":
        return "°C"
    return text


def normalize_precip_unit(raw_unit: Any) -> str:
    """Normalize precipitation unit label without converting numeric values."""
    text: str | None = _clean_text(raw_unit)
    return text if text is not None else "in"


def normalize_sunshine_unit(raw_unit: Any) -> str:
    """Normalize sunshine unit label without converting numeric values."""
    text: str | None = _clean_text(raw_unit)
    if text is None or text == "kWh/m2":
        return "kWh/m²"
    return text


def _sanitize_string_cell(value: str) -> str:
    """Neutralize spreadsheet formula prefixes on a non-numeric string."""
    if not value:
        return ""
    if value[0] in {"\t", "\r", "\n"}:
        return "'" + value
    stripped: str = value.lstrip(" \t\r\n")
    if (
        stripped
        and stripped[0] in {"=", "+", "-", "@"}
        and _NUMERIC_LITERAL_RE.match(stripped) is None
    ):
        return "'" + value
    return value


def sanitize_csv_cell(value: Any) -> int | float | str:
    """Neutralize spreadsheet formula prefixes on non-numeric string cells.

    Numeric ints/floats (including negative temperatures) are returned untouched
    so downstream spreadsheets and analysis tools preserve numeric types.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return _sanitize_string_cell(value)
    return str(value)


def extract_station_info(payload: dict[str, Any]) -> StationInfo:
    """Extract station confirmation details from a Replay payload."""
    station: dict[str, Any] = _as_dict(payload.get("station"))
    location: dict[str, Any] = _as_dict(station.get("location"))
    period: dict[str, Any] = _as_dict(payload.get("period"))
    units: dict[str, Any] = _as_dict(payload.get("units"))

    station_name: str | None = _clean_text(station.get("name"))
    place: str | None = _clean_text(location.get("place"))
    metro: str | None = _clean_text(location.get("metro"))
    display_name: str = station_name or place or "Unknown Station"
    name_from_location: bool = station_name is None and place is not None

    cover_sections: dict[str, Any] | None = _card_sections(payload, "cover")
    observations: dict[str, Any] = (
        _as_dict(cover_sections.get("observations"))
        if cover_sections is not None
        else {}
    )

    return StationInfo(
        display_name=display_name,
        name_from_location=name_from_location,
        year=_as_int(payload.get("year")),
        location=StationLocation(
            station_name=station_name,
            place=place,
            metro=metro,
            online_since=_clean_text(station.get("online_since")),
        ),
        period=StationPeriod(
            start=_clean_text(period.get("start")),
            end=_clean_text(period.get("end")),
            data_start_date=_clean_text(period.get("data_start_date")),
        ),
        units=StationUnits(
            temp=normalize_temp_unit(units.get("temp")),
            precip=normalize_precip_unit(units.get("precip")),
            sunshine=normalize_sunshine_unit(units.get("sunshine")),
        ),
        observations=StationObservations(
            count=_as_int(observations.get("count")),
            days_reporting=_as_int(observations.get("days_reporting")),
        ),
    )


def build_download_filename(station_info: StationInfo) -> str:
    """Build a safe ASCII ZIP filename from station metadata."""
    ascii_name: str = (
        station_info.display_name.lower()
        .encode("ascii", errors="ignore")
        .decode("ascii")
    )
    slug: str = _NON_SLUG_RE.sub("-", ascii_name).strip("-")[:60].strip("-")
    if not slug:
        slug = "station"
    if station_info.year is not None:
        return f"tempest-replay-{station_info.year}-{slug}.zip"
    return f"tempest-replay-{slug}.zip"


def _append_station_and_definitions(
    rows: list[SummaryRow],
    payload: dict[str, Any],
    info: StationInfo,
) -> None:
    """Append station metadata and threshold definition rows."""
    loc: StationLocation = info.location
    if loc.station_name is not None:
        rows.append(SummaryRow("station", "station_name", loc.station_name))
    if loc.place is not None:
        rows.append(SummaryRow("station", "location_place", loc.place))
    if loc.metro is not None:
        rows.append(SummaryRow("station", "location_metro", loc.metro))
    if loc.online_since is not None:
        rows.append(
            SummaryRow("station", "online_since", "", date_start=loc.online_since)
        )
    if info.year is not None:
        rows.append(SummaryRow("station", "year", info.year))
    if info.period.start is not None or info.period.end is not None:
        rows.append(
            SummaryRow(
                "station",
                "reporting_period",
                "",
                date_start=info.period.start or "",
                date_end=info.period.end or "",
            )
        )
    if info.period.data_start_date is not None:
        rows.append(
            SummaryRow(
                "station",
                "data_start_date",
                "",
                date_start=info.period.data_start_date,
            )
        )

    definitions: dict[str, Any] = _as_dict(payload.get("definitions"))
    threshold_specs: tuple[tuple[str, str, str, str], ...] = (
        ("hot_day", "high_at_or_above", info.units.temp, "high at or above"),
        ("very_hot_day", "high_at_or_above", info.units.temp, "high at or above"),
        ("ice_day", "high_below", info.units.temp, "high below"),
        ("freeze_night", "low_at_or_below", info.units.temp, "low at or below"),
        ("frigid_night", "low_at_or_below", info.units.temp, "low at or below"),
        ("thunder_day", "strikes_at_or_above", "strikes", "strikes at or above"),
    )
    for key, field, unit, note in threshold_specs:
        entry: dict[str, Any] = _as_dict(definitions.get(key))
        threshold_val: int | float | None = _as_number(entry.get(field))
        if threshold_val is not None:
            rows.append(
                SummaryRow(
                    "definitions",
                    f"{key}_threshold",
                    threshold_val,
                    unit=unit,
                    notes=note,
                )
            )

    sun_equiv: dict[str, Any] = _as_dict(definitions.get("sun_equivalents"))
    for key in sorted(sun_equiv):
        equiv_val: int | float | None = _as_number(sun_equiv.get(key))
        if equiv_val is not None:
            rows.append(SummaryRow("definitions", f"sun_equiv_{key}", equiv_val))


def _append_cover_rows(rows: list[SummaryRow], info: StationInfo) -> None:
    """Append cover card observation metrics."""
    if info.observations.count is not None:
        rows.append(SummaryRow("cover", "observations_count", info.observations.count))
    if info.observations.days_reporting is not None:
        rows.append(
            SummaryRow(
                "cover",
                "days_reporting",
                info.observations.days_reporting,
                unit="days",
            )
        )


def _append_temperature_extremes(
    rows: list[SummaryRow],
    sections: dict[str, Any],
    temp_unit: str,
) -> None:
    """Append temperature extremes rows."""
    extremes: dict[str, Any] = _as_dict(sections.get("extremes"))
    hottest: dict[str, Any] = _as_dict(extremes.get("hottest"))
    if (hottest_val := _as_number(hottest.get("value"))) is not None:
        rows.append(
            SummaryRow(
                "temperature",
                "hottest",
                hottest_val,
                unit=temp_unit,
                date_start=_clean_text(hottest.get("date")) or "",
            )
        )
    coldest: dict[str, Any] = _as_dict(extremes.get("coldest"))
    if (coldest_val := _as_number(coldest.get("value"))) is not None:
        cold_note: str = (
            "at sensor floor (or colder)"
            if coldest.get("at_sensor_floor") is True
            else ""
        )
        rows.append(
            SummaryRow(
                "temperature",
                "coldest",
                coldest_val,
                unit=temp_unit,
                date_start=_clean_text(coldest.get("date")) or "",
                notes=cold_note,
            )
        )
    if (year_range := _as_number(extremes.get("year_range"))) is not None:
        rows.append(SummaryRow("temperature", "year_range", year_range, unit=temp_unit))


def _append_temperature_spectrum_and_streaks(
    rows: list[SummaryRow],
    sections: dict[str, Any],
) -> None:
    """Append temperature spectrum counts and streak rows."""
    spectrum: dict[str, Any] = _as_dict(sections.get("spectrum"))
    for key, unit in (
        ("frigid_nights", "nights"),
        ("ice_days", "days"),
        ("freeze_nights", "nights"),
        ("hot_days", "days"),
        ("very_hot_days", "days"),
    ):
        if (count := _as_int(spectrum.get(key))) is not None:
            rows.append(SummaryRow("temperature", key, count, unit=unit))

    for streak_key, unit in (("hot_streak", "days"), ("freeze_streak", "nights")):
        streak: dict[str, Any] = _as_dict(sections.get(streak_key))
        if (streak_days := _as_int(streak.get("days"))) is not None:
            note: str = "still counting" if streak.get("still_counting") is True else ""
            rows.append(
                SummaryRow(
                    "temperature",
                    streak_key,
                    streak_days,
                    unit=unit,
                    date_start=_clean_text(streak.get("start")) or "",
                    date_end=_clean_text(streak.get("end")) or "",
                    notes=note,
                )
            )


def _append_temperature_events_and_bins(
    rows: list[SummaryRow],
    sections: dict[str, Any],
    temp_unit: str,
) -> None:
    """Append cooldown, swing, and most-common temperature bin rows."""
    cooldown: dict[str, Any] = _as_dict(sections.get("sharpest_cooldown"))
    if (drop := _as_number(cooldown.get("drop"))) is not None:
        before: int | float | None = _as_number(cooldown.get("high_day_before"))
        after: int | float | None = _as_number(cooldown.get("high"))
        cd_note: str = (
            f"previous day high {before} to {after} {temp_unit}"
            if before is not None and after is not None
            else ""
        )
        rows.append(
            SummaryRow(
                "temperature",
                "sharpest_cooldown",
                drop,
                unit=temp_unit,
                date_start=_clean_text(cooldown.get("date")) or "",
                notes=cd_note,
            )
        )

    swing: dict[str, Any] = _as_dict(sections.get("biggest_swing"))
    if (swing_val := _as_number(swing.get("swing"))) is not None:
        low: int | float | None = _as_number(swing.get("low"))
        high: int | float | None = _as_number(swing.get("high"))
        swing_note: str = (
            f"low {low} to high {high} {temp_unit}"
            if low is not None and high is not None
            else ""
        )
        rows.append(
            SummaryRow(
                "temperature",
                "biggest_swing",
                swing_val,
                unit=temp_unit,
                date_start=_clean_text(swing.get("date")) or "",
                notes=swing_note,
            )
        )

    for bin_key, count_field in (
        ("most_common_high", "days"),
        ("most_common_low", "nights"),
    ):
        bin_data: dict[str, Any] = _as_dict(sections.get(bin_key))
        bin_count: int | None = _as_int(bin_data.get(count_field))
        bin_start: int | float | None = _as_number(bin_data.get("bin_start"))
        bin_width: int | float | None = _as_number(bin_data.get("bin_width"))
        if bin_count is not None:
            bin_note: str = (
                f"bin {bin_start} to {bin_start + bin_width - 1} {temp_unit}"
                if bin_start is not None and bin_width is not None
                else ""
            )
            rows.append(
                SummaryRow(
                    "temperature",
                    bin_key,
                    bin_count,
                    unit=count_field,
                    notes=bin_note,
                )
            )


def _append_temperature_rows(
    rows: list[SummaryRow],
    sections: dict[str, Any],
    temp_unit: str,
) -> None:
    """Append temperature card summary rows."""
    _append_temperature_extremes(rows, sections, temp_unit)
    _append_temperature_spectrum_and_streaks(rows, sections)
    _append_temperature_events_and_bins(rows, sections, temp_unit)


def _append_standout_rows(
    rows: list[SummaryRow],
    card_key: str,
    sections: dict[str, Any],
    info: StationInfo,
) -> None:
    """Append temperature_standout or rain_standout highlight rows."""
    highlight: dict[str, Any] = _as_dict(sections.get("highlight"))
    if not highlight:
        return

    metric_key: str = _clean_text(highlight.get("metric")) or "highlight"
    label, unit_kind = _STANDOUT_METRIC_SPECS.get(metric_key, (metric_key, ""))
    unit_map: dict[str, str] = {
        "temp": info.units.temp,
        "precip": info.units.precip,
        "days": "days",
        "nights": "nights",
    }
    unit: str = unit_map.get(unit_kind, "")
    value: int | float | None = _as_number(highlight.get("value"))

    note_parts: list[str] = []
    top_pct: int | float | None = _as_number(highlight.get("top_pct"))
    compared_with: str | None = _clean_text(highlight.get("compared_with"))
    scope: str | None = _clean_text(highlight.get("scope"))
    if top_pct is not None and compared_with is not None:
        scope_text: str = f" ({scope})" if scope is not None else ""
        note_parts.append(f"Top {top_pct}% vs {compared_with}{scope_text}")
    elif top_pct is not None:
        note_parts.append(f"Top {top_pct}%")

    if highlight.get("at_sensor_floor") is True:
        note_parts.append("at sensor floor (or colder)")
    if highlight.get("value_differs_from_ranked") is True:
        note_parts.append("display value differs from ranked metric")

    rows.append(
        SummaryRow(
            card_key,
            f"standout_{metric_key}",
            value,
            unit=unit,
            notes=f"{label}; " + "; ".join(note_parts) if note_parts else label,
        )
    )


def _append_rain_rows(
    rows: list[SummaryRow],
    sections: dict[str, Any],
    precip_unit: str,
) -> None:
    """Append rain card summary rows."""
    rain_days: dict[str, Any] = _as_dict(sections.get("rain_days"))
    if (days := _as_int(rain_days.get("days"))) is not None:
        rows.append(SummaryRow("rain", "rain_days", days, unit="days"))

    total: dict[str, Any] = _as_dict(sections.get("total"))
    if (total_val := _as_number(total.get("value"))) is not None:
        rows.append(SummaryRow("rain", "total_rainfall", total_val, unit=precip_unit))

    wettest: dict[str, Any] = _as_dict(sections.get("wettest_day"))
    if (wettest_val := _as_number(wettest.get("value"))) is not None:
        rows.append(
            SummaryRow(
                "rain",
                "wettest_day",
                wettest_val,
                unit=precip_unit,
                date_start=_clean_text(wettest.get("date")) or "",
            )
        )

    rainiest: dict[str, Any] = _as_dict(sections.get("rainiest_month"))
    if (rainiest_val := _as_number(rainiest.get("value"))) is not None:
        rows.append(
            SummaryRow(
                "rain",
                "rainiest_month",
                rainiest_val,
                unit=precip_unit,
                date_start=_clean_text(rainiest.get("month")) or "",
            )
        )


def _append_lightning_rows(
    rows: list[SummaryRow],
    sections: dict[str, Any],
) -> None:
    """Append lightning card summary rows."""
    strikes: dict[str, Any] = _as_dict(sections.get("strikes"))
    if (strike_count := _as_int(strikes.get("count"))) is not None:
        rows.append(SummaryRow("lightning", "strikes", strike_count, unit="strikes"))

    thunder_days: dict[str, Any] = _as_dict(sections.get("thunder_days"))
    if (days := _as_int(thunder_days.get("days"))) is not None:
        rows.append(SummaryRow("lightning", "thunder_days", days, unit="days"))

    busiest: dict[str, Any] = _as_dict(sections.get("busiest_day"))
    if (busiest_strikes := _as_int(busiest.get("strikes"))) is not None:
        rows.append(
            SummaryRow(
                "lightning",
                "busiest_day",
                busiest_strikes,
                unit="strikes",
                date_start=_clean_text(busiest.get("date")) or "",
            )
        )


def _append_growing_season_and_sun_rows(
    rows: list[SummaryRow],
    payload: dict[str, Any],
    sunshine_unit: str,
) -> None:
    """Append growing_season and sun card summary rows."""
    growing: dict[str, Any] | None = _card_sections(payload, "growing_season")
    if growing is not None:
        spring: dict[str, Any] = _as_dict(growing.get("last_spring_freeze"))
        if (spring_date := _clean_text(spring.get("date"))) is not None:
            rows.append(
                SummaryRow(
                    "growing_season",
                    "last_spring_freeze",
                    "",
                    date_start=spring_date,
                )
            )
        fall: dict[str, Any] = _as_dict(growing.get("first_fall_freeze"))
        if (fall_date := _clean_text(fall.get("date"))) is not None:
            rows.append(
                SummaryRow(
                    "growing_season",
                    "first_fall_freeze",
                    "",
                    date_start=fall_date,
                )
            )
        frost_free: dict[str, Any] = _as_dict(growing.get("frost_free_days"))
        if (days := _as_int(frost_free.get("days"))) is not None:
            flags: list[str] = [
                flag
                for flag in ("still_counting", "from_jan1", "approximate")
                if frost_free.get(flag) is True
            ]
            rows.append(
                SummaryRow(
                    "growing_season",
                    "frost_free_days",
                    days,
                    unit="days",
                    notes=", ".join(flags),
                )
            )

    sun: dict[str, Any] | None = _card_sections(payload, "sun")
    if sun is not None:
        total_sun: dict[str, Any] = _as_dict(sun.get("total_sunshine"))
        if (sun_val := _as_number(total_sun.get("value"))) is not None:
            rows.append(
                SummaryRow("sun", "total_sunshine", sun_val, unit=sunshine_unit)
            )


def build_summary_rows(payload: dict[str, Any]) -> list[SummaryRow]:
    """Build tall/tidy summary rows across all enabled Replay sections."""
    info: StationInfo = extract_station_info(payload)
    rows: list[SummaryRow] = []

    _append_station_and_definitions(rows, payload, info)
    _append_cover_rows(rows, info)

    if (temp_sections := _card_sections(payload, "temperature")) is not None:
        _append_temperature_rows(rows, temp_sections, info.units.temp)

    for standout_key in ("temperature_standout", "rain_standout"):
        if (standout := _card_sections(payload, standout_key)) is not None:
            _append_standout_rows(rows, standout_key, standout, info)

    if (rain_sections := _card_sections(payload, "rain")) is not None:
        _append_rain_rows(rows, rain_sections, info.units.precip)

    if (lightning_sections := _card_sections(payload, "lightning")) is not None:
        _append_lightning_rows(rows, lightning_sections)

    _append_growing_season_and_sun_rows(rows, payload, info.units.sunshine)
    return rows


def build_monthly_rows(payload: dict[str, Any]) -> list[MonthlyTemperatureRow]:
    """Build monthly temperature rows when temperature.monthly is present."""
    temp_sections: dict[str, Any] | None = _card_sections(payload, "temperature")
    if temp_sections is None:
        return []
    raw_monthly: Any = temp_sections.get("monthly")
    if not isinstance(raw_monthly, list):
        return []

    temp_unit: str = normalize_temp_unit(_as_dict(payload.get("units")).get("temp"))
    rows: list[MonthlyTemperatureRow] = []
    for entry in raw_monthly:
        if not isinstance(entry, dict):
            continue
        month: str | None = _clean_text(entry.get("month"))
        if month is None:
            continue
        rows.append(
            MonthlyTemperatureRow(
                month=month,
                avg_high=_as_number(entry.get("avg_high")),
                avg_low=_as_number(entry.get("avg_low")),
                avg=_as_number(entry.get("avg")),
                days=_as_int(entry.get("days")),
                unit=temp_unit,
            )
        )
    return rows


def format_replay(payload: dict[str, Any]) -> FormattedReplay:
    """Format a decoded Replay payload into structured station and table data."""
    station: StationInfo = extract_station_info(payload)
    return FormattedReplay(
        station=station,
        filename=build_download_filename(station),
        summary_rows=build_summary_rows(payload),
        monthly_rows=build_monthly_rows(payload),
    )


def render_summary_csv(rows: list[SummaryRow]) -> str:
    """Serialize summary rows into an RFC 4180 CSV string."""
    buffer: io.StringIO = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(SUMMARY_HEADERS)
    for row in rows:
        writer.writerow(
            [
                sanitize_csv_cell(row.section),
                sanitize_csv_cell(row.metric),
                sanitize_csv_cell(row.value),
                sanitize_csv_cell(row.unit),
                sanitize_csv_cell(row.date_start),
                sanitize_csv_cell(row.date_end),
                sanitize_csv_cell(row.notes),
            ]
        )
    return buffer.getvalue()


def render_monthly_csv(rows: list[MonthlyTemperatureRow]) -> str:
    """Serialize monthly temperature rows into an RFC 4180 CSV string."""
    buffer: io.StringIO = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(MONTHLY_HEADERS)
    for row in rows:
        writer.writerow(
            [
                sanitize_csv_cell(row.month),
                sanitize_csv_cell(row.avg_high),
                sanitize_csv_cell(row.avg_low),
                sanitize_csv_cell(row.avg),
                sanitize_csv_cell(row.days),
                sanitize_csv_cell(row.unit),
            ]
        )
    return buffer.getvalue()


def build_zip_archive(
    payload: dict[str, Any],
    formatted: FormattedReplay,
) -> bytes:
    """Build an in-memory ZIP archive with replay.json and formatted CSVs."""
    buffer: io.BytesIO = io.BytesIO()
    replay_json_text: str = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    summary_csv_text: str = render_summary_csv(formatted.summary_rows)

    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("replay.json", replay_json_text.encode("utf-8"))
        archive.writestr("summary.csv", summary_csv_text.encode("utf-8"))
        if formatted.monthly_rows:
            monthly_csv_text: str = render_monthly_csv(formatted.monthly_rows)
            archive.writestr(
                "monthly_temperature.csv", monthly_csv_text.encode("utf-8")
            )

    return buffer.getvalue()
