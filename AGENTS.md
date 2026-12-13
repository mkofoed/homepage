# AGENTS.md

## Project

Personal developer showcase built with Django 6, PostgreSQL 18 with
TimescaleDB, Redis, Celery, Channels, HTMX, and Tailwind CSS v4. Containers and
CI run Python 3.14, and `pyproject.toml` pins `requires-python = ">=3.14"`.

That floor is load-bearing, not aspirational: `core/views.py`,
`dashboard/views.py`, and `dashboard/services/grid.py` use PEP 758 syntax
(unparenthesised multiple exception types, `except ValueError, AttributeError:`),
which is a `SyntaxError` on 3.13 and earlier. Ruff formats to that style because
`target-version = "py314"`. Do not "fix" those clauses by adding parentheses —
`ruff format --check` will fail. If you need to run anything on an older
interpreter, it will not import; use the container.
Production runs Uvicorn behind Nginx, publishes images to GHCR, and deploys to a
Hetzner VM.

Treat manifests, settings, Compose files, and the code as the source of truth.
`PROJECT_MAP.md` is the concise repository map and should be updated when
responsibilities or important paths move.

## Local development

Create `.env` from `.env.example`, then run:

```bash
docker compose up --build
```

The application is available at `http://localhost:8000`. The repository is
mounted at `/app` in the Python containers. Do not expose additional host ports
unless the feature requires them. Rebuild the relevant images after changing
Python or system dependencies.

## Before you commit — run the same gate as CI

`main` deploys to production on every push. `ci.yml` runs the gate on pull
requests, and `deploy.yml` calls the same workflow before it deploys, so work
on a branch and let it go green before merging; running it locally first is
faster than a round trip.

```bash
alias dcw='docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run'

dcw ruff check .
dcw ruff format --check .
dcw djlint core/templates blog/templates dashboard/templates --lint
dcw mypy .
dcw python manage.py check --settings=config.settings.test
dcw python manage.py check --deploy --settings=config.settings.production
dcw coverage run manage.py test --settings=config.settings.test && dcw coverage report

npm run build:css && git diff --stat -- static/css/tailwind.css   # must be empty

docker compose -f docker-compose.prod.yml config --quiet   # uses your local .env
```

CI also runs three checks that have no one-line local equivalent: the deploy
migration step (`manage.py migrate_for_deploy`) twice against a TimescaleDB
service container, plus a drift repair and a reverse-and-reapply of the
dashboard migrations; shellcheck on the shell scripts (also a pre-commit hook);
and, on pull requests only, a build of `Dockerfile.prod`.

All of these must be clean. A targeted test label is fine for fast feedback
during development, but it is not sufficient before merge.

Hooks that catch most of it at commit time:

```bash
uv sync --locked --extra dev && uv run pre-commit install
```

djLint is newly introduced and its ignore list in `pyproject.toml` has not yet
been tuned against these templates. It is `continue-on-error` in `ci.yml` for
that reason; once `--lint` is clean locally, remove that flag and let it block.

## Commands

Run Python commands in the `web` container. Always set `UV_CACHE_DIR` because
the development container user has no writable home directory.

```bash
# Targeted test: prefer the narrowest app, class, or method label
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run python manage.py test core.tests.RequestLifecycleTests --settings=config.settings.test

# Full automated test suite
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run python manage.py test --settings=config.settings.test

# Lint, format check, type check, and Django checks
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run ruff check .
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run ruff format --check .
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run mypy .
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run python manage.py check --settings=config.settings.test
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run python manage.py check --deploy --settings=config.settings.production

# Ordinary schema changes
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run python manage.py makemigrations <app>
docker compose exec -T -e UV_CACHE_DIR=/tmp/uv-cache web uv run python manage.py migrate

# Generated Tailwind output
npm run build:css

# Production Compose validation -- requires an existing .env (see "Local
# development" above); each service's env_file directive needs the file to
# exist even just for `config`, though its actual values are never read here.
docker compose -f docker-compose.prod.yml config --quiet
```

Use `npm ci` on a fresh checkout or after frontend dependency changes. Use the
smallest validation that covers the change, escalate when shared behavior is
affected, and always run `git diff --check` after edits. The test settings use
SQLite in memory, disable app migrations, replace Redis/Channels with in-memory
backends; they do not validate TimescaleDB SQL, continuous aggregates,
production proxy behavior, or deployment configuration. The `Migrations on
TimescaleDB` job in `ci.yml` covers the migrations themselves; proxy and
deployment behavior are only exercised by the post-deploy smoke test.

## Application boundaries

- `core/`: shared pages, health and metrics endpoints, system/GitHub services,
  Channels consumers, and the request-lifecycle demonstration.
- `blog/`: posts, Markdown rendering, public blog views, and blog templates.
- `dashboard/`: Energinet ingestion, electricity-price calculations, the live
  power-grid page, TimescaleDB models, Celery jobs, and dashboard HTMX
  partials.
- `showcase/`: public DRF demonstration endpoints and their service logic.
- `config/`: settings, root URL routing, ASGI/Channels routing, and Celery
  configuration.

Keep views thin: parse HTTP input, perform basic validation, call services, and
return responses. Put business logic, non-trivial queries, calculations, and
external calls in the owning app's `services/` package without depending on
`HttpRequest`. Keep models, migrations, tasks, tests, and templates in their
owning app. The shared page shell is `core/templates/core/base.html`.

For DRF endpoints, preserve throttling and update `extend_schema` metadata when
request parameters, responses, or behavior change. External HTTP calls must
have explicit timeouts and testable failure behavior; mock them in unit tests.

## Data, time, and background work

- Store and query timestamps as timezone-aware UTC. Convert to
  `Europe/Copenhagen` only for Danish calendar boundaries, tariffs, and display.
  Cover DST-sensitive behavior when changing energy calculations.
- `dashboard.SpotPrice` is a TimescaleDB hypertable uniquely keyed by
  `(timestamp, price_area)`. Ingestion must remain idempotent for both DK1 and
  DK2.
- The hourly, daily, monthly, and yearly spot-price models map read-only
  continuous aggregates and must remain `managed = False`.
- `dashboard.GridReading` is a hypertable keyed by its UTC minute; the poll
  overlaps earlier minutes on purpose, so ingestion must stay an upsert.
  `GridQuarterHour` maps its real-time 15-minute continuous aggregate and must
  remain `managed = False`. Exchange values keep Energinet's sign: positive
  means Denmark imports.
- Use generated migrations for ordinary Django schema changes. TimescaleDB
  hypertables, compression, policies, and continuous aggregates require
  explicit reversible SQL migrations and validation against PostgreSQL with
  TimescaleDB. Never rewrite an already-applied migration.
- Redis databases are intentionally separated: Celery broker `0`, result
  backend `1`, Django cache `2`, and Channels `3`. Coordinate any change across
  settings, workers, and deployment.
- Celery tasks should be bounded, idempotent where practical, and explicit
  about retries and time limits. Do not pass secrets or personal data in task
  payloads.
- Async Channels consumers must not call synchronous ORM or blocking I/O
  directly; use `database_sync_to_async` or `sync_to_async` at the boundary.
  Keep WebSocket routes in `config/ws_routing.py` and preserve production
  origin validation.

## Frontend

- Use `getattr(request, "htmx", False)` when selecting an HTMX partial versus a
  full page. Return app-owned partial templates for fragment requests.
- Preserve the existing `ds-*` design-system classes and Tailwind utilities.
  Bootstrap is not shipped. DaisyUI is a dependency, but do not replace the
  established design system with generic component classes.
- Edit `tailwind/tailwind.src.css`, templates, or source CSS as appropriate,
  then rebuild and commit `static/css/tailwind.css`; never hand-edit the
  generated Tailwind file.
- Prefer static JavaScript files for non-trivial behavior. When adding external
  browser resources or WebSocket endpoints, use explicit versions and update
  the Nginx Content Security Policy deliberately.
- Treat all server- and user-supplied values as untrusted. Prefer Django
  escaping, `json_script`, `textContent`, and DOM APIs. The blog Markdown
  pipeline must remain sanitized with `nh3`; do not use `mark_safe`, `|safe`,
  string-built HTML, or `innerHTML` for unsanitized values.

## Privacy and security invariants

- Never log, print, commit, or copy secrets. Document placeholders only in
  `.env.example`.
- The site does not track visitors. Do not reintroduce analytics, IP
  geolocation, or persistence of raw or hashed client addresses without an
  explicit requirement.
- Keep API validation, CSRF protection, authentication boundaries, rate
  limits, allowed-host/origin checks, security headers, and Nginx's unknown-host
  rejection intact unless a requirement explicitly changes them.

## Dependencies and generated files

- Manage Python dependencies only through `pyproject.toml` and `uv.lock`. Use
  `uv add`/`uv remove`; do not add `requirements.txt`, `Pipfile`, or manually
  edit `uv.lock`.
- Manage frontend dependencies through `package.json` and `package-lock.json`.
  Do not add a bundler or frontend framework without an explicit need.
- Do not commit `.env`, credentials, certificates, database dumps,
  `*.egg-info`, `__pycache__`, local caches, Celery schedule files,
  `node_modules`, or runtime-collected static/media directories.

## Deployment and change discipline

- Keep GitHub Actions pinned to immutable commit SHAs. Preserve least-privilege
  permissions, locked installs, build cache, SBOM, and provenance generation.
  Dependabot (`.github/dependabot.yml`) is what moves those SHA pins forward;
  review its pull requests rather than unpinning.
- The quality gate is defined once, in `ci.yml`. It runs on pull requests,
  and `deploy.yml` calls it (`workflow_call`) before build and deploy, so a
  check added there guards both. Jobs that only belong before merge (the
  `Dockerfile.prod` build) check `github.event_name == 'pull_request'`.
  djLint stays `continue-on-error` so a template nit cannot block a deploy.
  Its job names are the required checks in
  `scripts/setup-branch-protection.sh`; change both together.
- Deploy migrations go through `manage.py migrate_for_deploy`
  (`core/management/commands/`), never a bare `migrate` in `deploy.sh`, so
  CI runs exactly the production step. Never fake migrations unconditionally
  in a deploy script: an unconditional `--fake` back to an old migration is
  what once unrecorded 0006-0008 and broke the next deploy.
- After `deploy.sh`, `deploy.yml` smoke-tests the public site (health,
  `/grid/`, a hashed stylesheet) from outside. `vars.SITE_URL` overrides the
  default `https://mkofoed.dev`. Documentation-only pushes (`*.md`, `docs/`)
  do not deploy.
- Production uses immutable commit-SHA image tags. Changes to
  `Dockerfile.prod`, `docker-compose.prod.yml`, `.github/workflows/deploy.yml`,
  `deploy.sh`, `rollback.sh`, `setup_hetzner.sh`, or `nginx/` must preserve
  health checks, WebSocket proxying, static/media mounts, migrations, and
  rollback behavior. Validate the production Compose file after such changes.
- Read nearby code and tests before modifying behavior. Add regression tests
  for behavior changes, keep edits focused, and do not revert unrelated
  working-tree changes.
- Tests live in each app's `tests.py`. `dashboard/tests.py` pins the N1
  time-of-use bands, the DST offset used to pick them, and the idempotence of
  Energinet ingestion; `showcase/tests.py` pins the public API contract and the
  anonymous throttle. Those are the invariants most likely to break silently, so
  extend them rather than working around them.
- Update documentation when commands, architecture, environment variables, or
  user-visible behavior change.
- Do not commit, push, rewrite history, or run destructive Git commands unless
  explicitly requested.
