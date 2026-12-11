# Linux/macOS/CI shortcuts. On Windows without make, run the uv commands directly.
.PHONY: dev lint fmt test schema check dashboard

dev:            ## install Python 3.12 + dev tools
	uv sync --group dev

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

test:
	uv run pytest

schema:
	uv run python contracts/check_schemas.py

check: lint test schema   ## everything CI runs except gitleaks

dashboard:
	node dashboard/server.js
