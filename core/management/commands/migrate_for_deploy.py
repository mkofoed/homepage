"""Run migrations the way a production deploy needs them.

deploy.sh calls this instead of ``migrate`` so that CI can run exactly the same
step, twice in a row, against PostgreSQL with TimescaleDB.
"""

from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

# An old deploy step faked dashboard back to 0005 on every deploy. That left
# 0006-0008 unrecorded although they had run, so their tables exist.
GRID_TABLE = "dashboard_gridreading"
FIRST_GRID_MIGRATION = ("dashboard", "0006_gridreading_gridquarterhour")
LAST_FAKED_MIGRATION = "0008_drop_visitor_page_views"


def grid_migrations_need_rerecording() -> bool:
    """True only when the grid table exists but its creating migration is unrecorded."""
    if GRID_TABLE not in connection.introspection.table_names():
        return False
    applied = MigrationRecorder(connection).applied_migrations()
    return FIRST_GRID_MIGRATION not in applied


class Command(BaseCommand):
    help = "Repair known migration-record drift, then apply all migrations."

    def handle(self, *args: Any, **options: Any) -> None:
        verbosity = options["verbosity"]
        if grid_migrations_need_rerecording():
            self.stdout.write("Re-recording dashboard migrations 0006-0008 that already ran...")
            call_command("migrate", "dashboard", LAST_FAKED_MIGRATION, fake=True, verbosity=verbosity)
        call_command("migrate", interactive=False, verbosity=verbosity)
