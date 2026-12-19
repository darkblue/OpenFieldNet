UV ?= uv
COMPOSE ?= docker compose
PYTEST_ARGS ?=
export OFN_GIT_COMMIT ?= $(shell git rev-parse HEAD 2>/dev/null || echo unknown)
.PHONY: bootstrap dev demo test test-fast test-edge test-integration test-full lint build viewer prepare
prepare:
	python3 scripts/bootstrap.py
bootstrap: prepare
	$(UV) sync --locked --all-packages
	npm --prefix apps/dashboard ci
build: prepare
	npm --prefix apps/dashboard ci
	npm --prefix apps/dashboard run build
	$(COMPOSE) build api web
demo: build
	$(COMPOSE) up -d --no-build --wait --wait-timeout 150
dev: demo
	npm --prefix apps/dashboard run dev
test:
	$(UV) run --locked --all-packages pytest $(PYTEST_ARGS)
test-fast:
	$(UV) run --locked --all-packages pytest -m "not paced" $(PYTEST_ARGS)
test-edge:
	$(UV) run --locked --all-packages pytest -m edge $(PYTEST_ARGS)
test-integration:
	$(UV) run --locked --all-packages pytest tests/integration $(PYTEST_ARGS)
test-full: test review
	$(MAKE) lint
	cd apps/dashboard && npx playwright install chromium
	$(MAKE) e2e
	npm --prefix apps/dashboard run test:e2e -- --config playwright.flight.config.ts
lint:
	$(UV) run --locked --all-packages ruff check apps packages tests scripts deployments/migrations
	$(UV) run --locked --all-packages ruff format --check apps packages tests scripts deployments/migrations
	$(UV) run --locked --all-packages mypy packages/*/src apps/*/src/ofn_*
	npm --prefix apps/dashboard run lint
viewer:
	@sed -n 's/^OFN_VIEWER_TOKEN=//p' .env


.PHONY: e2e
e2e:
	npm --prefix apps/dashboard run test:e2e

.PHONY: operator
operator:
	@sed -n 's/^OFN_OPERATOR_TOKEN=//p' .env

.PHONY: sitl
sitl: build
	python3 scripts/bootstrap.py --sitl
	$(COMPOSE) -f compose.yaml -f compose.sitl.yaml --profile sitl build sitl-ingress
	$(COMPOSE) -f compose.yaml -f compose.sitl.yaml --profile sitl up -d --no-build --wait --wait-timeout 150

.PHONY: media
media: build
	python3 scripts/bootstrap_media.py
	$(COMPOSE) -f compose.yaml -f compose.media.yaml --profile media up -d --no-build --wait --wait-timeout 150

.PHONY: media-srt
media-srt: build
	python3 scripts/bootstrap_media.py
	$(COMPOSE) -f compose.yaml -f compose.media.yaml -f compose.media-srt.yaml --profile media up -d --no-build --wait --wait-timeout 150

.PHONY: ardupilot
ardupilot: build
	python3 scripts/bootstrap.py --ardupilot
	$(COMPOSE) -f compose.yaml -f compose.ardupilot.yaml --profile ardupilot build arducopter
	$(COMPOSE) -f compose.yaml -f compose.ardupilot.yaml --profile ardupilot up -d --no-build --wait --wait-timeout 150

.PHONY: review
review: prepare
	npm --prefix apps/dashboard ci
	npm --prefix apps/dashboard run build
	$(COMPOSE) -f compose.yaml -f compose.review.yaml build api web
	$(COMPOSE) -f compose.yaml -f compose.review.yaml up -d --no-build --wait --wait-timeout 150

.PHONY: communication-lab
OFN_COMMUNICATION_OUTPUT ?= .local/phase-07-4.json
communication-lab:
	$(UV) run --locked --all-packages python scripts/run_phase_74_labs.py --output "$(OFN_COMMUNICATION_OUTPUT)"
