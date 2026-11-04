# Repository Guidelines

## Project Structure & Module Organization

Application code lives in `src/enterprise_hybrid_rag/`. Keep configuration, database access, and HTTP concerns in separate modules. Add retrieval, ingestion, authorization, and generation modules only in their planned phases. Unit tests belong in `tests/unit/`; database tests belong in `tests/integration/`. Docker initialization is in `docker/`, operational commands in `scripts/`, and architecture decisions and phase tracking in `docs/`.

## Build, Test, and Development Commands

- `make bootstrap`: check prerequisites, create `.env` without overwriting it, and install locked dependencies.
- `make dev`: build and start the API and PostgreSQL through Docker Compose.
- `make down`: stop development services while preserving database data.
- `make test`: run unit tests without Docker or external model credentials.
- `make coverage`: run all tests against an isolated PostgreSQL container and enforce coverage.
- `make lint` and `make typecheck`: run Ruff and strict mypy checks.
- `make check`: run lint, types, and the complete test suite.

## Coding Style & Naming Conventions

Use Python 3.12, four-space indentation, explicit type annotations, and `snake_case` for modules and functions. Classes use `PascalCase`. Ruff enforces formatting and import order; use `make format` before submitting changes. Keep secrets out of exception messages, logs, fixtures, and commits. Commit `uv.lock` whenever dependencies change.

## Testing Guidelines

Use pytest and name files `test_*.py`. Mark database tests `integration`; they must use the dedicated test database, never development or production data. Coverage includes branches and must remain at least 90%. Test failure paths, access boundaries, and timeouts alongside successful behavior. Keep PR tests deterministic; real-model evaluations belong to the later evaluation workflow.

## Commit & Pull Request Guidelines

Use Conventional Commits: `type: lowercase imperative summary`, for example `feat: add document permissions`. This is the initial repository convention. Implement each phase on its own `phase/NN-description` branch and PR. Include scope, linked issues when present, validation evidence, and operational changes. Update `docs/plan.md` accurately. Leave PRs open for review; start dependent phases after the preceding phase is merged.
