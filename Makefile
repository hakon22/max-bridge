.PHONY: test lint

test:
	pytest

lint:
	ruff check app tests
	ruff format --check app tests
