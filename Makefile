.PHONY: install migrate test lint security serve web worker

install:
	.venv/bin/pip install --no-build-isolation --no-deps -e .

migrate:
	.venv/bin/alembic upgrade head

test:
	.venv/bin/pytest -v

lint:
	.venv/bin/ruff check axiara tests
	.venv/bin/mypy axiara

security:
	.venv/bin/bandit -r axiara -ll

serve:
	.venv/bin/uvicorn axiara.api.app:app --reload --host 127.0.0.1 --port 8000

web:
	cd frontend && npm run dev

worker:
	.venv/bin/python -m axiara.workflow.worker_main
