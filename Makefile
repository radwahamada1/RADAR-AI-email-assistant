# Convenience targets. Each wraps a documented command (see docs/DEVELOPMENT_GUIDE.md).
.PHONY: install lint typecheck test test-backend test-ml ext-install ext-check ext-e2e up down migrate

install:
	uv sync --all-packages --all-groups

lint:
	uv run ruff check . && uv run ruff format --check .

typecheck:
	cd backend && uv run mypy app

test-ml:
	cd ml && uv run pytest -q

test-backend:
	cd backend && uv run pytest -q

test: test-ml test-backend

migrate:
	cd backend && uv run alembic upgrade head

ext-install:
	cd apps/extension && npm ci

ext-check:
	cd apps/extension && npm run lint && npm run typecheck && npm test

ext-e2e:
	cd apps/extension && npm run test:e2e

up:
	docker compose up -d --build

down:
	docker compose down
