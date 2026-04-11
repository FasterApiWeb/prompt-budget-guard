.DEFAULT_GOAL := help
SHELL := /bin/bash

# ---------------------------------------------------------------------------
# Variables
# ---------------------------------------------------------------------------
PYTHON        := python3
PIP           := $(PYTHON) -m pip
SRC_DIR       := src/prompt_budget_guard
TEST_DIR      := tests
SCRIPTS_DIR   := scripts
MODEL         ?= gpt-4o
BENCH_SUITE   ?= all
BENCH_N       ?= 50
SERVE_HOST    ?= 0.0.0.0
SERVE_PORT    ?= 8000

# ---------------------------------------------------------------------------
# Phony targets
# ---------------------------------------------------------------------------
.PHONY: help install install-dev test test-cov lint lint-fix format \
        typecheck benchmark serve clean build publish-test publish

# ---------------------------------------------------------------------------
# Help
# ---------------------------------------------------------------------------
help: ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Variables (override with make <target> VAR=value):"
	@echo "  MODEL        Tokeniser model  [$(MODEL)]"
	@echo "  BENCH_SUITE  Benchmark suite  [$(BENCH_SUITE)]"
	@echo "  BENCH_N      Benchmark iters  [$(BENCH_N)]"
	@echo "  SERVE_HOST   MCP server host  [$(SERVE_HOST)]"
	@echo "  SERVE_PORT   MCP server port  [$(SERVE_PORT)]"

# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------
install: ## Install the package (production dependencies only)
	$(PIP) install --upgrade pip
	$(PIP) install -e .

install-dev: ## Install with all development dependencies + pre-commit hooks
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev]"
	pre-commit install --install-hooks
	@echo "Development environment ready."

# ---------------------------------------------------------------------------
# Test
# ---------------------------------------------------------------------------
test: ## Run the test suite
	$(PYTHON) -m pytest $(TEST_DIR) --tb=short -q

test-cov: ## Run tests with coverage report
	$(PYTHON) -m pytest $(TEST_DIR) \
		--tb=short \
		-q \
		--cov=$(SRC_DIR) \
		--cov-report=term-missing \
		--cov-report=html:htmlcov

test-watch: ## Re-run tests on file changes (requires pytest-watch)
	$(PYTHON) -m pytest_watch -- $(TEST_DIR) --tb=short -q

# ---------------------------------------------------------------------------
# Lint
# ---------------------------------------------------------------------------
lint: ## Run ruff linter and mypy type checker
	@echo "==> ruff (lint)"
	ruff check $(SRC_DIR) $(TEST_DIR) $(SCRIPTS_DIR)
	@echo "==> ruff (format check)"
	ruff format --check $(SRC_DIR) $(TEST_DIR) $(SCRIPTS_DIR)
	@echo "==> mypy"
	mypy $(SRC_DIR)

lint-fix: ## Auto-fix ruff lint violations and reformat
	ruff check --fix $(SRC_DIR) $(TEST_DIR) $(SCRIPTS_DIR)
	ruff format $(SRC_DIR) $(TEST_DIR) $(SCRIPTS_DIR)

format: lint-fix ## Alias for lint-fix

typecheck: ## Run mypy only
	mypy $(SRC_DIR)

# ---------------------------------------------------------------------------
# Benchmark
# ---------------------------------------------------------------------------
benchmark: ## Run performance benchmarks
	$(PYTHON) $(SCRIPTS_DIR)/benchmark.py \
		--suite $(BENCH_SUITE) \
		--model $(MODEL) \
		--iterations $(BENCH_N)

benchmark-csv: ## Run benchmarks and save results to benchmark_results/
	@mkdir -p benchmark_results
	$(PYTHON) $(SCRIPTS_DIR)/benchmark.py \
		--suite $(BENCH_SUITE) \
		--model $(MODEL) \
		--iterations $(BENCH_N) \
		--csv benchmark_results/$(shell date +%Y%m%d_%H%M%S)_$(BENCH_SUITE).csv
	@echo "Results saved to benchmark_results/"

# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------
serve: ## Start the MCP server
	$(PYTHON) -c "\
from prompt_budget_guard.mcp_server import serve; \
serve(host='$(SERVE_HOST)', port=$(SERVE_PORT))"

serve-dev: ## Start the MCP server with auto-reload (requires watchfiles)
	watchfiles \
		"$(PYTHON) -c \"from prompt_budget_guard.mcp_server import serve; serve(host='$(SERVE_HOST)', port=$(SERVE_PORT))\"" \
		$(SRC_DIR)

# ---------------------------------------------------------------------------
# Build & Publish
# ---------------------------------------------------------------------------
build: ## Build wheel and source distribution
	$(PYTHON) -m build
	twine check dist/*

publish-test: build ## Publish to TestPyPI
	twine upload --repository testpypi dist/*

publish: build ## Publish to PyPI (requires TWINE_USERNAME / TWINE_PASSWORD or keyring)
	twine upload dist/*

# ---------------------------------------------------------------------------
# Housekeeping
# ---------------------------------------------------------------------------
clean: ## Remove build artifacts, caches, and coverage data
	rm -rf dist/ build/ *.egg-info .eggs/
	rm -rf .pytest_cache/ .mypy_cache/ .ruff_cache/
	rm -rf htmlcov/ coverage.xml .coverage .coverage.*
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	@echo "Clean."
