from django.db import models


class PriceArea(models.TextChoices):
    DK1 = "DK1", "DK1 (West Denmark)"
    DK2 = "DK2", "DK2 (East Denmark)"


class SpotPrice(models.Model):
    id = models.BigAutoField(primary_key=True)
    timestamp = models.DateTimeField(
        help_text="UTC timestamp for this price interval",
    )
    price_area = models.CharField(
        max_length=3,
        choices=PriceArea.choices,
        default=PriceArea.DK1,
        help_text="Price area: DK1 (West) or DK2 (East)",
    )
    price_dkk = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Price in DKK per MWh",
    )
    price_eur = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Price in EUR per MWh",
    )

    class Meta:
        ordering = ["-timestamp"]
        constraints = [
            models.UniqueConstraint(
                fields=["timestamp", "price_area"],
                name="uq_spotprice_timestamp_area",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.price_area} {self.timestamp} — {self.price_dkk} DKK"


class SpotPriceHourly(models.Model):
    """Read-only: TimescaleDB hourly continuous aggregate."""

    bucket = models.DateTimeField(primary_key=True)
    price_area = models.CharField(max_length=3)
    avg_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    avg_price_eur = models.DecimalField(max_digits=12, decimal_places=6)
    min_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    max_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    sample_count = models.BigIntegerField()

    class Meta:
        managed = False
        db_table = "dashboard_spotprice_hourly"
        ordering = ["-bucket"]

    def __str__(self) -> str:
        return f"{self.price_area} {self.bucket:%Y-%m-%d %H:00}"


class SpotPriceDaily(models.Model):
    """Read-only: TimescaleDB daily continuous aggregate."""

    bucket = models.DateTimeField(primary_key=True)
    price_area = models.CharField(max_length=3)
    avg_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    avg_price_eur = models.DecimalField(max_digits=12, decimal_places=6)
    min_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    max_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    sample_count = models.BigIntegerField()

    class Meta:
        managed = False
        db_table = "dashboard_spotprice_daily"
        ordering = ["-bucket"]

    def __str__(self) -> str:
        return f"{self.price_area} {self.bucket:%Y-%m-%d}"


class SpotPriceMonthly(models.Model):
    """Read-only: TimescaleDB monthly continuous aggregate."""

    bucket = models.DateTimeField(primary_key=True)
    price_area = models.CharField(max_length=3)
    avg_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    avg_price_eur = models.DecimalField(max_digits=12, decimal_places=6)
    min_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    max_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    sample_count = models.BigIntegerField()

    class Meta:
        managed = False
        db_table = "dashboard_spotprice_monthly"
        ordering = ["-bucket"]

    def __str__(self) -> str:
        return f"{self.price_area} {self.bucket:%Y-%m}"


class SpotPriceYearly(models.Model):
    """Read-only: TimescaleDB yearly continuous aggregate."""

    bucket = models.DateTimeField(primary_key=True)
    price_area = models.CharField(max_length=3)
    avg_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    avg_price_eur = models.DecimalField(max_digits=12, decimal_places=6)
    min_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    max_price_dkk = models.DecimalField(max_digits=12, decimal_places=6)
    sample_count = models.BigIntegerField()

    class Meta:
        managed = False
        db_table = "dashboard_spotprice_yearly"
        ordering = ["-bucket"]

    def __str__(self) -> str:
        return f"{self.price_area} {self.bucket:%Y}"


class GridReading(models.Model):
    """One minute of the Danish power system, from Energinet's PowerSystemRightNow.

    Stored in a TimescaleDB hypertable partitioned on ``timestamp``; one row per minute
    makes the timestamp itself the natural, idempotent key. Exchange columns follow
    Energinet's convention: positive means power flows into the first-named area
    (Denmark imports), negative means it flows out.
    """

    timestamp = models.DateTimeField(primary_key=True, help_text="UTC minute the values are valid for")
    co2_g_per_kwh = models.FloatField(null=True, help_text="Estimated CO2 intensity, g/kWh")
    production_large_mw = models.FloatField(null=True, help_text="Plants >= 100 MW")
    production_small_mw = models.FloatField(null=True, help_text="Plants < 100 MW")
    solar_mw = models.FloatField(null=True)
    offshore_wind_mw = models.FloatField(null=True)
    onshore_wind_mw = models.FloatField(null=True)
    exchange_dk1_de_mw = models.FloatField(null=True)
    exchange_dk1_nl_mw = models.FloatField(null=True)
    exchange_dk1_gb_mw = models.FloatField(null=True)
    exchange_dk1_no_mw = models.FloatField(null=True)
    exchange_dk1_se_mw = models.FloatField(null=True)
    exchange_dk1_dk2_mw = models.FloatField(null=True)
    exchange_dk2_de_mw = models.FloatField(null=True)
    exchange_dk2_se_mw = models.FloatField(null=True)
    exchange_bornholm_se_mw = models.FloatField(null=True)

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self) -> str:
        return f"Grid {self.timestamp:%Y-%m-%d %H:%M}"


class GridQuarterHour(models.Model):
    """Read-only: TimescaleDB 15-minute continuous aggregate over ``GridReading``.

    Real-time aggregation is enabled, so the newest, not-yet-materialised buckets are
    computed from the raw hypertable at query time.
    """

    bucket = models.DateTimeField(primary_key=True)
    co2_g_per_kwh = models.FloatField(null=True)
    wind_mw = models.FloatField(null=True)
    solar_mw = models.FloatField(null=True)
    plants_mw = models.FloatField(null=True)
    net_import_mw = models.FloatField(null=True)
    sample_count = models.BigIntegerField()

    class Meta:
        managed = False
        db_table = "dashboard_grid_quarterhour"
        ordering = ["bucket"]

    def __str__(self) -> str:
        return f"Grid {self.bucket:%Y-%m-%d %H:%M}"
