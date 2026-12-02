.PHONY: install setup update doctor run test lint typecheck check
install setup:
	uv sync --locked
update:
	uv lock --upgrade
	uv sync --locked
doctor:
	uv run ai-agent doctor
run:
	uv run ai-agent
test:
	uv run pytest -q
lint:
	uv run ruff check .
	uv run ruff format --check .
typecheck:
	uv run mypy src
check: lint typecheck test

