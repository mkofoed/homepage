import json
from unittest.mock import patch

from asgiref.testing import ApplicationCommunicator
from channels.routing import URLRouter
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from blog.models import Post
from config.ws_routing import websocket_urlpatterns
from core.management.commands import migrate_for_deploy


class HomeViewTests(TestCase):
    @patch("core.services.github_service.get_github_stats", return_value=None)
    def test_home_links_to_posts_by_primary_key(self, mock_github_stats) -> None:
        author = User.objects.create_user("author")
        post = Post.objects.create(
            author=author,
            title="Published post",
            content="Content",
            status=Post.Status.PUBLISHED,
        )

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("blog_detail", args=[post.pk]))
        mock_github_stats.assert_called_once()


class HealthCheckTests(TestCase):
    @patch("core.services.system_metrics.check_database_health", return_value=(False, 0.0))
    def test_health_check_returns_service_unavailable_when_database_is_down(self, mock_health_check) -> None:
        response = self.client.get(reverse("health_check"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "unhealthy")
        mock_health_check.assert_called_once()


class RequestLifecycleTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    @patch("core.tasks.complete_request_lifecycle.delay")
    def test_request_lifecycle_dispatches_a_task_for_a_valid_correlation_id(self, mock_delay) -> None:
        mock_delay.return_value.id = "12345678-1234-1234-1234-123456789012"

        response = self.client.post(
            reverse("request_lifecycle"),
            data='{"correlation_id": "12345678-1234-1234-1234-123456789012"}',
            content_type="application/json",
            HTTP_X_REAL_IP="203.0.113.10",
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["correlation_id"], "12345678-1234-1234-1234-123456789012")
        mock_delay.assert_called_once_with("12345678-1234-1234-1234-123456789012")

    def test_request_lifecycle_rejects_an_invalid_correlation_id(self) -> None:
        response = self.client.post(
            reverse("request_lifecycle"),
            data='{"correlation_id": "not-a-uuid"}',
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    @patch("core.tasks.complete_request_lifecycle.delay")
    def test_request_lifecycle_throttles_repeated_requests_from_the_same_client(self, mock_delay) -> None:
        mock_delay.return_value.id = "12345678-1234-1234-1234-123456789012"
        payload = '{"correlation_id": "12345678-1234-1234-1234-123456789012"}'

        first_response = self.client.post(
            reverse("request_lifecycle"),
            data=payload,
            content_type="application/json",
            HTTP_X_REAL_IP="203.0.113.10",
        )
        second_response = self.client.post(
            reverse("request_lifecycle"),
            data=payload,
            content_type="application/json",
            HTTP_X_REAL_IP="203.0.113.10",
        )

        self.assertEqual(first_response.status_code, 202)
        self.assertEqual(second_response.status_code, 429)

    @patch("core.tasks.complete_request_lifecycle.delay")
    def test_rotating_x_forwarded_for_does_not_bypass_the_throttle(self, mock_delay) -> None:
        mock_delay.return_value.id = "12345678-1234-1234-1234-123456789012"
        payload = '{"correlation_id": "12345678-1234-1234-1234-123456789012"}'

        responses = [
            self.client.post(
                reverse("request_lifecycle"),
                data=payload,
                content_type="application/json",
                HTTP_X_FORWARDED_FOR=spoofed,
            )
            for spoofed in ("198.51.100.1", "198.51.100.2")
        ]

        self.assertEqual([r.status_code for r in responses], [202, 429])


class PresenceConsumerTests(SimpleTestCase):
    """Drives the consumer over raw ASGI; channels.testing would pull in daphne."""

    def setUp(self) -> None:
        cache.clear()

    def tearDown(self) -> None:
        cache.clear()

    async def _connect(self, path: str) -> ApplicationCommunicator:
        scope = {"type": "websocket", "path": path, "headers": [], "query_string": b"", "subprotocols": []}
        communicator = ApplicationCommunicator(URLRouter(websocket_urlpatterns), scope)
        await communicator.send_input({"type": "websocket.connect"})
        self.assertEqual((await communicator.receive_output())["type"], "websocket.accept")
        return communicator

    async def _receive_count(self, communicator: ApplicationCommunicator) -> int:
        message = await communicator.receive_output()
        return int(json.loads(message["text"])["count"])

    async def test_count_tracks_connects_and_disconnects(self) -> None:
        first = await self._connect("/ws/presence/dashboard/")
        self.assertEqual(await self._receive_count(first), 1)

        second = await self._connect("/ws/presence/dashboard/")
        self.assertEqual(await self._receive_count(second), 2)
        self.assertEqual(await self._receive_count(first), 2)

        await second.send_input({"type": "websocket.disconnect", "code": 1000})
        await second.wait()
        self.assertEqual(await self._receive_count(first), 1)

        await first.send_input({"type": "websocket.disconnect", "code": 1000})
        await first.wait()
        self.assertEqual(await cache.aget("presence_count_dashboard"), 0)

    async def test_page_names_that_are_not_valid_group_names_are_rejected(self) -> None:
        scope = {"type": "websocket", "path": "/ws/presence/not valid!/", "headers": [], "query_string": b""}
        communicator = ApplicationCommunicator(URLRouter(websocket_urlpatterns), scope)
        await communicator.send_input({"type": "websocket.connect"})

        with self.assertRaises(ValueError):
            await communicator.wait()


class GridLiveConsumerTests(TestCase):
    """ws/grid/ sends the current snapshot on connect and relays each pushed minute."""

    SNAPSHOT = {"timestamp": "2026-12-13T13:00:00+00:00", "co2_g_per_kwh": 150.0}

    async def test_connect_sends_the_current_snapshot_and_relays_updates(self) -> None:
        from channels.layers import get_channel_layer

        from dashboard.services.grid import GRID_GROUP

        scope = {"type": "websocket", "path": "/ws/grid/", "headers": [], "query_string": b"", "subprotocols": []}
        with patch("dashboard.services.grid.get_grid_snapshot", return_value=self.SNAPSHOT):
            communicator = ApplicationCommunicator(URLRouter(websocket_urlpatterns), scope)
            await communicator.send_input({"type": "websocket.connect"})
            self.assertEqual((await communicator.receive_output())["type"], "websocket.accept")
            first = json.loads((await communicator.receive_output())["text"])

        self.assertEqual(first, {"type": "grid_update", "snapshot": self.SNAPSHOT})

        update = {"timestamp": "2026-12-13T13:01:00+00:00", "co2_g_per_kwh": 149.0}
        await get_channel_layer().group_send(GRID_GROUP, {"type": "grid.update", "snapshot": update})
        relayed = json.loads((await communicator.receive_output())["text"])
        self.assertEqual(relayed["snapshot"], update)

        await communicator.send_input({"type": "websocket.disconnect", "code": 1000})
        await communicator.wait()


class VisitorMapRedirectTests(SimpleTestCase):
    def test_the_retired_visitor_map_redirects_to_the_live_grid(self) -> None:
        response = self.client.get("/visitors/")

        self.assertRedirects(response, reverse("grid_live"), status_code=301, fetch_redirect_response=False)


class MigrateForDeployTests(TestCase):
    """The deploy migration step only re-records migrations in the one known broken state."""

    def setUp(self) -> None:
        self.recorder = MigrationRecorder(connection)
        self.recorder.ensure_schema()
        self.recorder.record_unapplied(*migrate_for_deploy.FIRST_GRID_MIGRATION)

    def test_rerecords_when_table_exists_but_migration_is_unrecorded(self) -> None:
        self.assertTrue(migrate_for_deploy.grid_migrations_need_rerecording())

    def test_leaves_recorded_migrations_alone(self) -> None:
        self.recorder.record_applied(*migrate_for_deploy.FIRST_GRID_MIGRATION)
        self.assertFalse(migrate_for_deploy.grid_migrations_need_rerecording())

    def test_fresh_database_migrates_normally(self) -> None:
        with patch.object(connection.introspection, "table_names", return_value=[]):
            self.assertFalse(migrate_for_deploy.grid_migrations_need_rerecording())

    @patch("core.management.commands.migrate_for_deploy.call_command")
    def test_command_fakes_forward_then_migrates(self, call_command) -> None:
        migrate_for_deploy.Command().run_from_argv(["manage.py", "migrate_for_deploy"])
        self.assertEqual(call_command.call_count, 2)
        fake_call, migrate_call = call_command.call_args_list
        self.assertEqual(fake_call.args, ("migrate", "dashboard", migrate_for_deploy.LAST_FAKED_MIGRATION))
        self.assertTrue(fake_call.kwargs["fake"])
        self.assertEqual(migrate_call.args, ("migrate",))
        self.assertNotIn("fake", migrate_call.kwargs)

    @patch("core.management.commands.migrate_for_deploy.call_command")
    def test_command_only_migrates_when_records_are_intact(self, call_command) -> None:
        self.recorder.record_applied(*migrate_for_deploy.FIRST_GRID_MIGRATION)
        migrate_for_deploy.Command().run_from_argv(["manage.py", "migrate_for_deploy"])
        call_command.assert_called_once()
        self.assertEqual(call_command.call_args.args, ("migrate",))
