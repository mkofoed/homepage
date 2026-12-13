# Project map

This is a navigation aid. The code, manifests, settings, and Compose files are
the source of truth.

## Django apps

### `core/`

- `views.py`: homepage, architecture, health, metrics, and request-lifecycle
  endpoints. `/visitors/` permanently redirects to the live grid.
- `consumers.py`: presence, electricity-price, live-grid, and
  request-lifecycle WebSocket consumers.
- `tasks.py`: bounded Celery work for the request-lifecycle demonstration.
- `services/github_service.py`: cached GitHub API integration.
- `services/system_metrics.py`: database and host metrics.
- `services/request_lifecycle.py`: cache probe, rate-limit hashing, and
  Channels progress publishing.
- `templates/core/base.html`: shared base template extended by public pages.
- `templates/core/`: homepage, about, architecture, API playground, and
  partial templates.
- `templates/registration/`: authentication templates.

### `blog/`

- `models.py`: blog post model and publication state.
- `views.py` and `urls.py`: public index, paginated HTMX list, and detail
  routes.
- `templatetags/markdown_extras.py`: Markdown conversion followed by `nh3`
  sanitization.
- `templates/blog/`: full pages and HTMX list partial.
- `management/commands/populate_blog.py`: development content seeder.

### `dashboard/`

- `models.py`: the `SpotPrice` and `GridReading` hypertable models and
  unmanaged read-only TimescaleDB continuous-aggregate models.
- `views.py` and `urls.py`: dashboard shell and HTMX chart/hero fragments. The
  live-grid page (`/grid/`) and its JSON fallback (`/api/grid/live/`) are
  routed from `config/urls.py`.
- `services/grid.py`: PowerSystemRightNow ingestion (one-minute upserts with
  catch-up after downtime), the live snapshot, and the 24-hour history.
- `services/energinet.py`: timeout-bounded Energi Data Service ingestion and
  idempotent DK1/DK2 upserts.
- `services/current_price.py`: current-price, comparison, and cache logic.
- `services/price_chart.py`: UTC/Copenhagen period handling, Danish tariffs,
  and chart series.
- `tasks.py`: scheduled ingestion, WebSocket price broadcasts, and the
  every-minute grid poll that pushes to `ws/grid/`.
- `migrations/`: Django schema plus TimescaleDB hypertable, compression,
  policy, and continuous-aggregate SQL.
- `management/commands/`: price polling and historical backfills.

### `showcase/`

- `views.py` and `urls.py`: public DRF showcase endpoints with
  drf-spectacular metadata.
- `services/algorithms.py` and `services/content.py`: endpoint-independent
  demonstration logic.

## Configuration

- `config/settings/base.py`: shared Django, Redis, Channels, DRF, logging,
  Sentry, Celery, and beat configuration.
- `config/settings/development.py`: local debug behavior.
- `config/settings/test.py`: in-memory SQLite/cache/channel layer with
  migrations disabled.
- `config/settings/production.py`: HTTPS, cookies, HSTS, WhiteNoise, and JSON
  logging.
- `config/urls.py`: root HTTP routes, OpenAPI schema, and Swagger UI.
- `config/asgi.py`: HTTP and WebSocket protocol routing with production origin
  validation.
- `config/ws_routing.py`: WebSocket URL patterns.
- `config/celery.py`: Celery application bootstrap.

## Frontend

- `static/css/design-system.css`: hand-written design system: light/dark
  `--ds-*` tokens, typography, `ds-*` components, site chrome, and page
  sections. The single place to change colours or type.
- `tailwind/tailwind.src.css`: Tailwind v4 input; maps `ds-*` Tailwind colours
  onto the `--ds-*` custom properties so utilities follow the active theme.
- `static/css/tailwind.css`: generated, committed Tailwind output.
- `static/js/site.js`: navigation menus, theme toggle, hero session-log reveal.
- `static/js/request-lifecycle.js`: request-lifecycle WebSocket/fetch client.
- `static/js/grid-live.js`: live-grid flow map, 24-hour SVG charts, and
  WebSocket client with polling fallback.

## Infrastructure

- `Dockerfile`: local development image with locked development dependencies.
- `Dockerfile.prod`: multi-stage runtime image and Tailwind build.
- `docker-compose.yml`: local web, PostgreSQL/TimescaleDB, Redis, worker, and
  beat services.
- `docker-compose.prod.yml`: production networks, persistent volumes,
  health checks, and immutable application image selection.
- `nginx/`: TLS proxy, security headers, rate limiting, static/media serving,
  unknown-host rejection, and WebSocket upgrades.
- `deploy.sh`: database startup, TimescaleDB initialization, migration
  (`manage.py migrate_for_deploy`, in `core/management/commands/`),
  static collection, rollout, health check, and rollback trigger.
- `rollback.sh`: previous-image rollback and health verification.
- `setup_hetzner.sh`: VM bootstrap.
- `scripts/setup-branch-protection.sh`: idempotent branch-protection rule for
  `main`; the required checks must match the job names in `ci.yml`.
- `.github/workflows/ci.yml`: the one quality gate, for pull requests and
  (via `workflow_call`) deploys — lint, template lint, type check, Django
  checks, tests with coverage, stale-Tailwind detection, production Compose
  validation, migrations against a TimescaleDB service container, shellcheck,
  and on pull requests a `Dockerfile.prod` build.
- `.github/workflows/deploy.yml`: calls `ci.yml`, then GHCR image publication,
  SBOM/provenance, VM deployment, and an external smoke test.
- `.github/dependabot.yml`: weekly updates for GitHub Actions SHA pins, uv,
  npm, and base images.

## Dependency and instruction files

- `pyproject.toml` and `uv.lock`: Python metadata and locked dependencies.
- `package.json` and `package-lock.json`: frontend scripts and locked
  dependencies.
- `.env.example`: documented configuration placeholders.
- `.python-version`: the interpreter `uv` selects on the host (3.14, a hard
  requirement — see `AGENTS.md`).
- `.pre-commit-config.yaml`: local mirror of the CI gate (ruff, djLint,
  file hygiene, shellcheck).
- `.editorconfig`: shared indentation, encoding, and line-ending rules.
- `AGENTS.md`: repository-specific development and safety instructions.
- `CONTRIBUTING.md`: branch, quality-gate, and pull-request workflow.
- `LICENSE`: MIT.
