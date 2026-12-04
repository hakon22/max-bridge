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
	ruff check app tests && ruff format --check app tests && pytest

lint:
	ruff check app tests && ruff format --check app tests

test:
	pytest
