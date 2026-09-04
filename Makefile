.PHONY: install install-all demo test cov lint fmt evals data api gateway-test tf-validate docker clean

PY ?= python

install:            ## core deps (offline demo, tests, evals)
	$(PY) -m pip install -e ".[dev]"

install-all:        ## everything incl. FastAPI, SQLAlchemy, LangGraph, rapidfuzz
	$(PY) -m pip install -e ".[all]"

demo:               ## full offline end-to-end walkthrough
	$(PY) -m app.cli demo

test:
	$(PY) -m pytest

cov:
	$(PY) -m pytest --cov=app --cov-report=term-missing --cov-fail-under=80

lint:
	ruff check . && ruff format --check .

fmt:
	ruff format . && ruff check --fix .

evals:              ## writes evals/report.md, exits non-zero below thresholds
	$(PY) -m evals.run

data:               ## regenerate synthetic data (deterministic)
	$(PY) -m app.data.synthetic

api:
	uvicorn app.api.main:app --reload --port 8000

gateway-test:
	cd connector-dotnet && dotnet test

tf-validate:
	cd infra/terraform && terraform fmt -check -recursive && terraform init -backend=false && terraform validate

docker:
	docker compose up --build

clean:
	rm -rf var .pytest_cache .ruff_cache **/__pycache__ connector-dotnet/**/bin connector-dotnet/**/obj
