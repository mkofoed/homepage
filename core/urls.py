from django.contrib.auth.decorators import login_required
from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("architecture/", views.architecture, name="architecture"),
    # The visitor map was replaced by the live power grid; keep old links working.
    path("visitors/", RedirectView.as_view(pattern_name="grid_live", permanent=True)),
    path("api/playground/", views.api_playground, name="api_playground"),
    path("health/", views.health_check, name="health_check_home"),
    path("api/health/", views.health_check, name="health_check"),
    path("api/github-stats/", views.github_stats, name="github_stats"),
    path("api/request-lifecycle/", views.request_lifecycle, name="request_lifecycle"),
    path("api/metrics/", login_required(views.metrics), name="metrics"),
    path("api/metrics/public/", views.public_metrics, name="public_metrics"),
]
