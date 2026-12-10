.PHONY: setup fixture fixture-usb check lint format typecheck test test-unit docs icon

# FIXTURE_ARGS, e.g. "--source /path/to/rekordbox --seed 2 -n 80" (spec §12.1)
FIXTURE_ARGS ?=

setup:
	uv sync
	$(MAKE) fixture

fixture:
	uv run python scripts/make_fixture.py $(FIXTURE_ARGS)

# USB_ARGS, e.g. "--volume /Volumes/MYSTICK" (spec §12.1, USB)
USB_ARGS ?=

fixture-usb:
	uv run python scripts/make_usb_fixture.py $(USB_ARGS)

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

# Regenerate docs/tool-reference.md after changing a tool (NFR-07).
docs:
	uv run python scripts/gen_tool_reference.py

icon:
	uv run python scripts/make_icon.py

check: lint typecheck test
	uv run python scripts/check_no_tracked_db.py
	uv run python scripts/gen_tool_reference.py --check
