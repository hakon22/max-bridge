.PHONY: api web web-prod migrate check lint test

api:
	env ENVIRONMENT=development python -m app.main

web:
	npm run dev --prefix web

web-prod:
	npm run build --prefix web && npm run preview --prefix web

migrate:
	python -m app.migrate

check:
	python3 -m ruff check app tests && python3 -m ruff format --check app tests && python3 -m pytest

lint:
	python3 -m ruff check app tests && python3 -m ruff format --check app tests

test:
	python3 -m pytest
