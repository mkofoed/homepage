"""Live state of the Danish power system, from Energinet's PowerSystemRightNow dataset.

The dataset has one-minute resolution and needs no API key. Readings are upserted into
the ``GridReading`` hypertable; the page reads the newest row for the live view and the
``GridQuarterHour`` continuous aggregate for the last 24 hours.

Exchange values follow Energinet's sign convention: positive means power flows into the
first-named area (Denmark imports), negative means it flows out (Denmark exports).
"""

import datetime
from dataclasses import dataclass
from typing import Any

import httpx
import structlog
from django.core.cache import cache
from django.utils import timezone

from dashboard.models import GridQuarterHour, GridReading
from dashboard.services.energinet import _parse_utc_timestamp

logger = structlog.get_logger()

POWER_SYSTEM_URL = "https://api.energidataservice.dk/dataset/PowerSystemRightNow"
REQUEST_TIMEOUT_SECONDS = 10.0

GRID_GROUP = "grid_live"
SNAPSHOT_CACHE_KEY = "grid:snapshot:v1"
HISTORY_CACHE_KEY = "grid:history:v1"
CACHE_TIMEOUT = 60

# A normal poll only needs the last few minutes; after downtime it catches up, but never
# further back than the 24 hours the page shows.
DEFAULT_LOOKBACK_MINUTES = 30
MAX_LOOKBACK_MINUTES = 24 * 60
HISTORY_HOURS = 24
# Energinet usually publishes within a couple of minutes; older than this is flagged.
STALE_AFTER = datetime.timedelta(minutes=10)

# Energinet column -> GridReading field.
FIELD_MAP = {
    "CO2Emission": "co2_g_per_kwh",
    "ProductionGe100MW": "production_large_mw",
    "ProductionLt100MW": "production_small_mw",
    "SolarPower": "solar_mw",
    "OffshoreWindPower": "offshore_wind_mw",
    "OnshoreWindPower": "onshore_wind_mw",
    "Exchange_DK1_DE": "exchange_dk1_de_mw",
    "Exchange_DK1_NL": "exchange_dk1_nl_mw",
    "Exchange_DK1_GB": "exchange_dk1_gb_mw",
    "Exchange_DK1_NO": "exchange_dk1_no_mw",
    "Exchange_DK1_SE": "exchange_dk1_se_mw",
    "Exchange_DK1_DK2": "exchange_dk1_dk2_mw",
    "Exchange_DK2_DE": "exchange_dk2_de_mw",
    "Exchange_DK2_SE": "exchange_dk2_se_mw",
    "Exchange_Bornholm_SE": "exchange_bornholm_se_mw",
}


@dataclass(frozen=True)
class Interconnector:
    """A cable between a Danish area and a neighbour. Positive MW flows into ``area``."""

    id: str
    area: str
    neighbour: str
    field: str


INTERCONNECTORS = (
    Interconnector("dk1-no", "DK1", "NO", "exchange_dk1_no_mw"),
    Interconnector("dk1-se", "DK1", "SE", "exchange_dk1_se_mw"),
    Interconnector("dk1-gb", "DK1", "GB", "exchange_dk1_gb_mw"),
    Interconnector("dk1-nl", "DK1", "NL", "exchange_dk1_nl_mw"),
    Interconnector("dk1-de", "DK1", "DE", "exchange_dk1_de_mw"),
    Interconnector("dk2-se", "DK2", "SE", "exchange_dk2_se_mw"),
    Interconnector("dk2-de", "DK2", "DE", "exchange_dk2_de_mw"),
    Interconnector("bh-se", "BH", "SE", "exchange_bornholm_se_mw"),
)
# The Great Belt link is internal: it moves power between DK1 and DK2, not across the border.
GREAT_BELT = Interconnector("dk1-dk2", "DK1", "DK2", "exchange_dk1_dk2_mw")


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def parse_records(records: list[dict[str, Any]]) -> list[GridReading]:
    """Turn Energinet records into unsaved ``GridReading`` rows, skipping unusable ones."""
    readings = []
    for record in records:
        raw_timestamp = record.get("Minutes1UTC")
        timestamp = _parse_utc_timestamp(raw_timestamp) if isinstance(raw_timestamp, str) else None
        if timestamp is None:
            continue
        values = {field: _as_float(record.get(column)) for column, field in FIELD_MAP.items()}
        if all(value is None for value in values.values()):
            continue
        readings.append(GridReading(timestamp=timestamp, **values))
    return readings


def _lookback_minutes(now: datetime.datetime) -> int:
    latest = GridReading.objects.order_by("-timestamp").values_list("timestamp", flat=True).first()
    if latest is None:
        return MAX_LOOKBACK_MINUTES
    gap = int((now - latest).total_seconds() // 60) + 5
    return max(DEFAULT_LOOKBACK_MINUTES, min(gap, MAX_LOOKBACK_MINUTES))


def fetch_grid_readings(now: datetime.datetime | None = None) -> int:
    """Fetch recent minutes from Energinet and upsert them. Returns rows written.

    Idempotent: a minute that is fetched again (Energinet revises its CO2 estimate)
    updates the existing row instead of duplicating it.
    """
    now = now or timezone.now()
    params = {"start": f"now-PT{_lookback_minutes(now)}M", "sort": "Minutes1UTC ASC", "limit": "0"}

    try:
        with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            response = client.get(POWER_SYSTEM_URL, params=params)
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError, ValueError:
        logger.warning("grid_fetch_failed", exc_info=True)
        return 0

    records = payload.get("records") if isinstance(payload, dict) else None
    readings = parse_records(records if isinstance(records, list) else [])
    if not readings:
        logger.warning("grid_no_records")
        return 0

    GridReading.objects.bulk_create(
        readings,
        update_conflicts=True,
        unique_fields=["timestamp"],
        update_fields=list(FIELD_MAP.values()),
    )
    cache.delete_many([SNAPSHOT_CACHE_KEY, HISTORY_CACHE_KEY])
    logger.info("grid_readings_upserted", count=len(readings))
    return len(readings)


def _sum(*values: float | None) -> float | None:
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def build_snapshot(reading: GridReading, now: datetime.datetime) -> dict[str, Any]:
    """Shape one reading for the page: production mix, flows, and derived totals."""
    production = {
        "offshore_wind": reading.offshore_wind_mw,
        "onshore_wind": reading.onshore_wind_mw,
        "solar": reading.solar_mw,
        "plants_large": reading.production_large_mw,
        "plants_small": reading.production_small_mw,
    }
    total_production = _sum(*production.values())
    renewable = _sum(reading.offshore_wind_mw, reading.onshore_wind_mw, reading.solar_mw)
    net_import = _sum(*(getattr(reading, link.field) for link in INTERCONNECTORS))

    renewable_share = None
    if total_production and renewable is not None:
        renewable_share = round(100 * renewable / total_production, 1)

    consumption = None
    if total_production is not None and net_import is not None:
        consumption = total_production + net_import

    flows = [
        {"id": link.id, "area": link.area, "neighbour": link.neighbour, "mw": _round(getattr(reading, link.field))}
        for link in (*INTERCONNECTORS, GREAT_BELT)
    ]

    return {
        "timestamp": reading.timestamp.isoformat(),
        "stale": now - reading.timestamp > STALE_AFTER,
        "co2_g_per_kwh": _round(reading.co2_g_per_kwh),
        "production": {key: _round(value) for key, value in production.items()},
        "total_production_mw": _round(total_production),
        "renewable_share_pct": renewable_share,
        "net_import_mw": _round(net_import),
        "consumption_mw": _round(consumption),
        "flows": flows,
    }


def get_grid_snapshot(now: datetime.datetime | None = None) -> dict[str, Any] | None:
    """Return the newest reading shaped for the page, or ``None`` before the first poll."""
    now = now or timezone.now()
    cached = cache.get(SNAPSHOT_CACHE_KEY)
    if cached is not None:
        snapshot = dict(cached)
        snapshot["stale"] = now - datetime.datetime.fromisoformat(snapshot["timestamp"]) > STALE_AFTER
        return snapshot

    reading = GridReading.objects.order_by("-timestamp").first()
    if reading is None:
        return None

    snapshot = build_snapshot(reading, now)
    cache.set(SNAPSHOT_CACHE_KEY, snapshot, CACHE_TIMEOUT)
    return snapshot


def get_grid_history(now: datetime.datetime | None = None) -> list[dict[str, Any]]:
    """Return 15-minute averages for the last 24 hours from the continuous aggregate."""
    cached = cache.get(HISTORY_CACHE_KEY)
    if cached is not None:
        return list(cached)

    now = now or timezone.now()
    rows = (
        GridQuarterHour.objects.filter(bucket__gte=now - datetime.timedelta(hours=HISTORY_HOURS))
        .order_by("bucket")
        .values("bucket", "co2_g_per_kwh", "wind_mw", "solar_mw", "plants_mw", "net_import_mw")
    )
    history = [
        {
            "t": row["bucket"].isoformat(),
            "co2": _round(row["co2_g_per_kwh"]),
            "wind": _round(row["wind_mw"]),
            "solar": _round(row["solar_mw"]),
            "plants": _round(row["plants_mw"]),
            "net_import": _round(row["net_import_mw"]),
        }
        for row in rows
    ]
    cache.set(HISTORY_CACHE_KEY, history, CACHE_TIMEOUT)
    return history
