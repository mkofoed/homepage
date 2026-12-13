"""Turn GridReading into a compressed hypertable with a real-time 15-minute aggregate.

Lifecycle of one minute of grid data:
- raw rows land in a 1-day-chunk hypertable,
- chunks older than 2 days are compressed,
- a continuous aggregate keeps 15-minute averages (real-time, so the newest buckets
  are computed from raw rows at query time),
- raw chunks are dropped after 30 days and aggregate buckets after 400 days.
"""

from django.db import migrations

# Interconnectors to neighbouring countries. DK1<->DK2 is internal and is excluded from
# the net exchange, matching Energinet's own Exchange_Sum.
NET_IMPORT_SQL = (
    "exchange_dk1_de_mw + exchange_dk1_nl_mw + exchange_dk1_gb_mw + exchange_dk1_no_mw"
    " + exchange_dk1_se_mw + exchange_dk2_de_mw + exchange_dk2_se_mw + exchange_bornholm_se_mw"
)

FORWARD_SQL = f"""
SELECT create_hypertable(
    'dashboard_gridreading', 'timestamp',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

ALTER TABLE dashboard_gridreading SET (
    timescaledb.compress,
    timescaledb.compress_orderby = 'timestamp DESC'
);

SELECT add_compression_policy(
    'dashboard_gridreading',
    compress_after => INTERVAL '2 days',
    if_not_exists => TRUE
);

CREATE MATERIALIZED VIEW IF NOT EXISTS dashboard_grid_quarterhour
WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
SELECT
    time_bucket('15 minutes', "timestamp") AS bucket,
    AVG(co2_g_per_kwh) AS co2_g_per_kwh,
    AVG(offshore_wind_mw + onshore_wind_mw) AS wind_mw,
    AVG(solar_mw) AS solar_mw,
    AVG(production_large_mw + production_small_mw) AS plants_mw,
    AVG({NET_IMPORT_SQL}) AS net_import_mw,
    COUNT(*) AS sample_count
FROM dashboard_gridreading
GROUP BY time_bucket('15 minutes', "timestamp")
WITH NO DATA;

SELECT add_continuous_aggregate_policy('dashboard_grid_quarterhour',
    start_offset => INTERVAL '2 days',
    end_offset => INTERVAL '15 minutes',
    schedule_interval => INTERVAL '15 minutes',
    if_not_exists => TRUE);

SELECT add_retention_policy('dashboard_gridreading', drop_after => INTERVAL '30 days', if_not_exists => TRUE);
SELECT add_retention_policy('dashboard_grid_quarterhour', drop_after => INTERVAL '400 days', if_not_exists => TRUE);
"""

REVERSE_SQL = """
SELECT remove_retention_policy('dashboard_grid_quarterhour', if_exists => TRUE);
SELECT remove_retention_policy('dashboard_gridreading', if_exists => TRUE);
SELECT remove_continuous_aggregate_policy('dashboard_grid_quarterhour', if_exists => TRUE);
DROP MATERIALIZED VIEW IF EXISTS dashboard_grid_quarterhour CASCADE;
SELECT remove_compression_policy('dashboard_gridreading', if_exists => TRUE);
ALTER TABLE dashboard_gridreading SET (timescaledb.compress = false);
"""


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("dashboard", "0006_gridreading_gridquarterhour"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
