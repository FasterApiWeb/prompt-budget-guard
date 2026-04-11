.DEFAULT_GOAL := help
SHELL := /bin/bash

PYTHON        := python3
PIP           := $(PYTHON) -m pip
CORE_DIR      := core
CLI_DIR       := cli
MCP_DIR       := mcp
EXT_DIR       := vscode-extension
TESTS_DIR     := $(CORE_DIR)/tests
SCRIPTS_DIR   := scripts
MODEL         ?= gpt-4o
BENCH_SUITE   ?= all
BENCH_N       ?= 50
BENCH_MODE    ?= latency
SERVE_HOST    ?= 0.0.0.0
SERVE_PORT    ?= 8000

.PHONY: help install-all install-dev test lint build-cli build-ext serve-mcp benchmark clean

help: ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Variables: MODEL=$(MODEL) BENCH_SUITE=$(BENCH_SUITE) BENCH_N=$(BENCH_N) BENCH_MODE=$(BENCH_MODE)"

install-all: ## Editable install: core (+dev), cli, mcp
	$(PIP) install --upgrade pip
	$(PIP) install -e "$(CORE_DIR)[dev]"
	$(PIP) install -e "$(CLI_DIR)"
	$(PIP) install -e "$(MCP_DIR)"

install-dev: install-all ## Same as install-all + pre-commit hooks
	pre-commit install --install-hooks

test: ## Run pytest (core library tests)
	$(PYTHON) -m pytest $(TESTS_DIR) --tb=short -q

lint: ## Ruff + mypy + eslint (extension)
	$(PYTHON) -m ruff check $(CORE_DIR)/src $(CLI_DIR)/src $(MCP_DIR)/src $(TESTS_DIR) $(SCRIPTS_DIR)
	$(PYTHON) -m ruff format --check $(CORE_DIR)/src $(CLI_DIR)/src $(MCP_DIR)/src $(TESTS_DIR) $(SCRIPTS_DIR)
	$(PYTHON) -m mypy $(CORE_DIR)/src/prompt_budget_guard $(CLI_DIR)/src/pbg_cli $(MCP_DIR)/src/pbg_mcp
	@if command -v npm >/dev/null 2>&1; then \
		cd $(EXT_DIR) && npm ci && npm run lint; \
	else \
		echo "npm not found; skipping eslint for $(EXT_DIR)"; \
	fi

build-cli: ## Build CLI wheel (requires core installed for runtime)
	cd $(CLI_DIR) && $(PYTHON) -m build

build-ext: ## Build VSIX (requires npm)
	cd $(EXT_DIR) && npm ci && npm run package

serve-mcp: ## Run MCP HTTP server
	$(PYTHON) -m pbg_mcp.mcp_server

benchmark: ## Run benchmarks (BENCH_MODE=latency|savings)
	$(PYTHON) $(SCRIPTS_DIR)/benchmark.py --mode $(BENCH_MODE) --suite $(BENCH_SUITE) --model $(MODEL) --iterations $(BENCH_N)

clean: ## Remove caches and build outputs
	rm -rf dist/ build/ */dist/ */build/ *.egg-info */*.egg-info .eggs/
	rm -rf .pytest_cache/ .mypy_cache/ .ruff_cache/ htmlcov/ coverage.xml .coverage .coverage.*
	rm -rf $(EXT_DIR)/node_modules $(EXT_DIR)/out $(EXT_DIR)/*.vsix
	find . -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
