"""Drop the table left behind by the removed ``visitors`` app.

The visitor map was replaced by the live power grid page, and the app's own migrations
went with it, so this cleanup lives here. The table never received rows in production
(GeoIP was never configured), and the drop cannot be reversed into data.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("dashboard", "0007_gridreading_timescaledb"),
    ]

    operations = [
        migrations.RunSQL(
            sql="DROP TABLE IF EXISTS page_views CASCADE;",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
