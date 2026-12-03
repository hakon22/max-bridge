.PHONY: api web migrate check db lint test

api:
	env ENVIRONMENT=development python -m app.main

web:
	npm run dev --prefix web

migrate:
	python -m app.migrate

check:
	ruff check app tests
	ruff format --check app tests
	pytest

db:
	docker compose -f docker-compose.dev.yml up -d --wait postgres

lint:
	ruff check app tests
	ruff format --check app tests

test:
	pytest
