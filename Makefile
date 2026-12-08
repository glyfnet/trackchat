.PHONY: setup fixture check lint format typecheck test test-unit

setup:
	uv sync
	@echo "Fixture build (make fixture) arrives in T2."

fixture:
	@echo "scripts/make_fixture.py arrives in T2 (FR-70)." && exit 1

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

typecheck:
	uv run mypy

test:
	uv run pytest --cov --cov-report=term-missing

test-unit:
	uv run pytest tests/unit

check: lint typecheck test
	uv run python scripts/check_no_tracked_db.py
