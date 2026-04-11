"""CLI entry points for prompt-budget-guard."""

from __future__ import annotations

from pathlib import Path

import click

from prompt_budget_guard.estimator import TokenEstimator
from prompt_budget_guard.packer import ContextPacker as FileContextPacker


@click.group()
@click.version_option(version="0.1.0", prog_name="pbg")
def main() -> None:
    """Prompt budget guard — token estimates and context packing."""


@main.command("estimate")
@click.argument("text", required=False, default="")
@click.option("--file", "file_path", type=click.Path(path_type=Path), help="Read text from file.")
@click.option("--model", default="gpt-4o", show_default=True)
def estimate_cmd(text: str, file_path: Path | None, model: str) -> None:
    """Estimate token count for text or a file."""
    body = file_path.read_text(encoding="utf-8") if file_path is not None else text
    est = TokenEstimator(model=model)
    r = est.estimate(body)
    click.echo(f"model={r.model} tokens={r.token_count} encoding={r.encoding_name}")


@main.command("pack")
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("--query", required=True, help="Relevance query for BM25 ranking.")
@click.option("--budget", type=int, required=True, help="Token budget.")
@click.option("--model", default="gpt-4o", show_default=True)
def pack_cmd(paths: tuple[Path, ...], query: str, budget: int, model: str) -> None:
    """Pack files into a token budget (prints included paths)."""
    if not paths:
        raise click.UsageError("Provide at least one file path.")
    packer = FileContextPacker(model=model)
    result = packer.pack(list(paths), budget_tokens=budget, query=query)
    for p in result.included:
        click.echo(p)


if __name__ == "__main__":
    main()
