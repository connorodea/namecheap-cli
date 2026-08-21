.PHONY: install install-full dev test lint check clean

install:
	python -m pip install -e .

install-full:
	python -m pip install -e '.[full]'

dev:
	python -m pip install -e '.[dev,full]'

test:
	pytest

lint:
	ruff check .

check: lint test
	python -m compileall -q src

clean:
	rm -rf .pytest_cache .ruff_cache .coverage htmlcov build dist
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
