.DEFAULT_GOAL := help
.PHONY: help install demo serve test lint format charts docker

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  make %-8s %s\n", $$1, $$2}'

install: ## Create .venv with the app and dev tools (needs uv)
	uv sync --extra dev

demo: ## Price the sample homestay and run the backtest
	uv run staypricer demo

serve: ## Start the API on http://127.0.0.1:8000 (docs at /docs)
	uv run staypricer serve

test: ## Run the test suite with coverage
	uv run --extra dev pytest --cov

lint: ## Lint, check formatting and type-check
	uv run --extra dev ruff check .
	uv run --extra dev ruff format --check .
	uv run --extra dev mypy

format: ## Auto-format and fix lint
	uv run --extra dev ruff format .
	uv run --extra dev ruff check --fix .

charts: ## Redraw the README charts into docs/images
	uv run --extra charts staypricer charts --out docs/images

docker: ## Build and run the API container on port 8000
	docker build -t staypricer .
	docker run --rm -p 8000:8000 staypricer
