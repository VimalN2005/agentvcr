"""Packaging, __all__ export contract, py.typed, and CLI surface verification tests."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

import agentvcr
from agentvcr.cli.main import app


def test_public_api_exports_and_py_typed() -> None:
    assert agentvcr.__version__ == "1.0.0"
    for symbol in agentvcr.__all__:
        assert hasattr(agentvcr, symbol), f"Missing exported symbol: {symbol}"

    pkg_dir = Path(agentvcr.__file__).parent
    assert (pkg_dir / "py.typed").exists()


def test_cli_help_lists_all_subcommands() -> None:
    res = CliRunner().invoke(app, ["--help"])
    assert res.exit_code == 0
    for cmd in (
        "list",
        "inspect",
        "diff",
        "export",
        "import",
        "delete",
        "report",
        "verify",
        "scan",
        "pack",
        "unpack",
        "verify-checksum",
        "scorecard",
        "html",
        "studio",
        "proxy",
        "audit-all",
        "debug",
        "compact",
        "dataset",
        "stats",
        "doctor",
    ):
        assert cmd in res.output, f"Missing CLI subcommand {cmd!r} in --help"
