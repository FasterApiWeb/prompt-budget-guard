"""Tests for the ``pbg wrap`` CLI command."""

from __future__ import annotations

import json
import os
import stat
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


@pytest.fixture(autouse=True)
def _suppress_alias_hint(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Pre-create the first-use marker so the hint panel never fires during tests."""
    marker = tmp_path / ".wrap-first-use"
    marker.touch()
    monkeypatch.setattr("pbg_cli.cli._WRAP_MARKER_PATH", marker)


@pytest.fixture()
def fake_claude(tmp_path: Path) -> str:
    """Create a fake ``claude`` script that echoes a JSON usage line."""
    script = tmp_path / "claude"
    script.write_text(
        '#!/bin/sh\necho \'{"input_tokens": 20, "output_tokens": 5}\'\n',
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


@pytest.fixture()
def fake_claude_plain(tmp_path: Path) -> str:
    """Fake ``claude`` that outputs plain text (no JSON usage)."""
    script = tmp_path / "claude"
    script.write_text(
        '#!/bin/sh\necho "Hello from Claude"\n',
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def _combined_output(result: object) -> str:
    """Get combined stdout+stderr from a CliRunner result."""
    parts: list[str] = []
    out = getattr(result, "output", None)
    if out:
        parts.append(out)
    err = getattr(result, "stderr", None)
    if err:
        parts.append(err)
    return "\n".join(parts)


class TestWrapBasic:
    def test_no_args_shows_usage_error(self, isolated_db: str) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["wrap"])
        assert result.exit_code != 0

    def test_wrap_streams_and_prints_cost_summary(
        self, isolated_db: str, fake_claude: str
    ) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--", fake_claude, "-p", "Hello world"],
        )
        assert result.exit_code == 0, _combined_output(result)
        combined = _combined_output(result)
        assert "[pbg]" in combined

    def test_wrap_with_budget_passes_when_under(
        self, isolated_db: str, fake_claude: str
    ) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--budget", "999999", "--", fake_claude, "-p", "tiny"],
        )
        assert result.exit_code == 0, _combined_output(result)
        assert "[pbg]" in _combined_output(result)

    def test_wrap_plain_output_no_json_usage(
        self, isolated_db: str, fake_claude_plain: str
    ) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--", fake_claude_plain, "-p", "short"],
        )
        assert result.exit_code == 0, _combined_output(result)
        assert "[pbg]" in _combined_output(result)


class TestWrapBudgetExceeded:
    def test_exit_code_1_when_over_budget(self, isolated_db: str) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--budget", "1", "--", "false", "-p", "x " * 500],
        )
        assert result.exit_code == 1

    def test_cheapest_option_shown(self, isolated_db: str) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--budget", "1", "--", "false", "-p", "x " * 500],
        )
        assert result.exit_code == 1
        combined = _combined_output(result)
        assert "Budget exceeded" in combined
        assert "Cheapest option" in combined
        assert "Haiku" in combined


class TestWrapForce:
    def test_force_proceeds_despite_budget(
        self, isolated_db: str, fake_claude: str
    ) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--budget", "1", "--force", "--", fake_claude, "-p", "x " * 500],
        )
        assert result.exit_code == 0, _combined_output(result)
        combined = _combined_output(result)
        assert "Budget exceeded" in combined
        assert "--force active" in combined
        assert "[pbg]" in combined

    def test_force_records_forced_metadata(
        self, isolated_db: str, fake_claude: str
    ) -> None:
        from prompt_budget_guard.tracker import UsageTracker

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--budget", "1", "--force", "--", fake_claude, "-p", "x " * 500],
        )
        assert result.exit_code == 0

        tr = UsageTracker(isolated_db)
        records = tr.get_records(limit=5)
        found_forced = False
        for r in records:
            meta = json.loads(r.metadata) if r.metadata else {}
            if meta.get("forced") is True:
                found_forced = True
                break
        assert found_forced, f"Expected 'forced' in metadata, got: {[r.metadata for r in records]}"


class TestWrapModelOverride:
    def test_model_flag_injects_model_arg(
        self, isolated_db: str, fake_claude: str
    ) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--model", "haiku", "--", fake_claude, "-p", "Hello"],
        )
        assert result.exit_code == 0, _combined_output(result)
        assert "haiku" in _combined_output(result)


class TestAliasHint:
    def test_first_use_prints_hint(
        self, isolated_db: str, fake_claude: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        marker = tmp_path / ".new-marker"
        monkeypatch.setattr("pbg_cli.cli._WRAP_MARKER_PATH", marker)
        assert not marker.exists()

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--", fake_claude, "-p", "Hello"],
        )
        assert result.exit_code == 0, _combined_output(result)
        combined = _combined_output(result)
        assert "alias claude" in combined or "zshrc" in combined
        assert marker.exists()

    def test_second_use_no_hint(
        self, isolated_db: str, fake_claude: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        marker = tmp_path / ".existing-marker"
        marker.touch()
        monkeypatch.setattr("pbg_cli.cli._WRAP_MARKER_PATH", marker)

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--", fake_claude, "-p", "Hello"],
        )
        assert result.exit_code == 0
        combined = _combined_output(result)
        assert "alias claude" not in combined


class TestCostSummaryFormat:
    def test_cost_summary_has_expected_parts(
        self, isolated_db: str, fake_claude: str
    ) -> None:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--", fake_claude, "-p", "Hello"],
        )
        assert result.exit_code == 0
        combined = _combined_output(result)
        assert "[pbg]" in combined
        assert " in + " in combined
        assert " out |" in combined
        assert "project:" in combined

    def test_project_from_env(
        self,
        isolated_db: str,
        fake_claude: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("PBG_PROJECT", "my-cool-project")
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["wrap", "--", fake_claude, "-p", "Hello"],
        )
        assert result.exit_code == 0
        assert "project: my-cool-project" in _combined_output(result)
