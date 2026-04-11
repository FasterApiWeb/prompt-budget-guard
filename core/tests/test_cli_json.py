"""Smoke tests for ``pbg`` JSON flags (used by the VS Code extension)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest
from click.testing import CliRunner
from pbg_cli.cli import main


@pytest.fixture()
def isolated_db(monkeypatch: pytest.MonkeyPatch) -> str:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setenv("PBG_DB", path)
    try:
        yield path
    finally:
        Path(path).unlink(missing_ok=True)


def test_estimate_json(isolated_db: str) -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["estimate", "--json", "Hello from pbg json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert "tokens" in data
    assert "cost_usd" in data
    assert "window_pct" in data
    assert data["warning_level"] in ("ok", "warning", "critical")


def test_estimate_compare_json(isolated_db: str) -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["estimate", "--compare", "--json", "Compare me"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert "models" in data
    assert len(data["models"]) == 3
    families = {m["family"] for m in data["models"]}
    assert families == {"haiku", "sonnet", "opus"}


def test_report_today_json(isolated_db: str) -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["report", "--today", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["has_daily_budget"] is False
    assert "spend_usd" in data


def test_budget_check_json(isolated_db: str) -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["budget", "check", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["pct_used"] == 0.0
    assert data["over_budget"] is False
