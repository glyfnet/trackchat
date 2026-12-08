.PHONY: setup fixture check lint format typecheck test test-unit

# FIXTURE_ARGS, e.g. "--source /path/to/rekordbox --seed 2 -n 80" (spec §12.1)
FIXTURE_ARGS ?=

setup:
	uv sync
	$(MAKE) fixture

fixture:
	uv run python scripts/make_fixture.py $(FIXTURE_ARGS)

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
