.PHONY: bootstrap dev down logs run worker indexer lint format typecheck test test-integration coverage check build smoke migrate

bootstrap:
	bash scripts/bootstrap.sh

dev:
	docker compose up --build --wait --wait-timeout 120

down:
	docker compose down --remove-orphans

logs:
	docker compose logs -f api worker indexer db

run:
	uv run --locked uvicorn enterprise_hybrid_rag.main:create_app --factory --no-access-log --reload

worker:
	uv run --locked rag-worker

indexer:
	uv run --locked rag-index

lint:
	uv run --locked ruff check .
	uv run --locked ruff format --check .

format:
	uv run --locked ruff check --fix .
	uv run --locked ruff format .

typecheck:
	uv run --locked mypy src

test:
	uv run --locked rag-assets --ocr-only
	uv run --locked pytest -m 'not integration'

test-integration:
	bash scripts/test-integration.sh -m integration

coverage:
	uv run --locked rag-assets --ocr-only
	bash scripts/test-integration.sh --cov --cov-report=term-missing --cov-report=xml

check: lint typecheck coverage

build:
	docker build --tag enterprise-hybrid-rag:local .

smoke:
	bash scripts/smoke.sh
	docker compose run --rm --no-deps -T migrate python - < scripts/smoke-access.py

migrate:
	uv run --locked rag-migrate upgrade head

.PHONY: ui-install ui-dev ui-check
ui-install:
	npm --prefix frontend ci

ui-dev:
	npm --prefix frontend run dev

ui-check:
	npm --prefix frontend run check
	npm --prefix frontend run build
	npm --prefix frontend test

.PHONY: test-browser
test-browser:
	uv run --locked rag-assets --ocr-only
	npm --prefix frontend run build
	RUN_BROWSER_TESTS=1 bash scripts/test-integration.sh tests/integration/test_browser_journeys.py -m browser -s

.PHONY: eval-system
eval-system:
	uv run --locked rag-assets
	RUN_SYSTEM_EVALUATION=1 TEST_DATABASE_PORT=55434 TEST_COMPOSE_PROJECT_NAME=enterprise-hybrid-rag-evaluation bash scripts/test-integration.sh tests/integration/test_system_evaluation.py -s

.PHONY: smoke-production
smoke-production:
	bash scripts/smoke-production.sh

.PHONY: test-recovery
test-recovery:
	bash scripts/test-recovery.sh

.PHONY: test-onboarding
test-onboarding:
	bash scripts/test-onboarding.sh

.PHONY: local-up local-down local-demo local-check local-status local-logs
local-up:
	bash scripts/local-stack.sh up
local-down:
	bash scripts/local-stack.sh down
local-demo:
	bash scripts/local-stack.sh demo
local-check:
	bash scripts/local-stack.sh check
local-status:
	bash scripts/local-stack.sh status
local-logs:
	bash scripts/local-stack.sh logs

.PHONY: eval-enterprise
eval-enterprise:
	bash scripts/validate-enterprise.sh
