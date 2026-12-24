"""Tests for the uv-aide command-line interface."""

import json
import os

import pytest

from uv_aide.catalog import Package
from uv_aide.cli import (
    main,
    read_posix_key,
    render_package_selector,
    render_packages,
    uvpy_main,
    visible_len,
)


def test_suggest_table_explains_package(capsys) -> None:
    exit_code = main(["suggest", "langsmith"])

    output = capsys.readouterr().out
    normalized = " ".join(output.replace("│", " ").split())
    assert exit_code == 0
    assert "langsmith" in output
    assert "observability" in output
    assert "LangSmith" in output
    assert "Observability and Evaluation Platform" in normalized


def test_suggest_names_is_suitable_for_shell_completion(capsys) -> None:
    exit_code = main(["suggest", "sql", "--format", "names"])

    assert exit_code == 0
    names = capsys.readouterr().out.splitlines()
    assert {"sqlalchemy", "sqlfluff", "sqlglot", "sqlite-vec", "sqlmodel"} <= set(names)


def test_suggest_json_returns_structured_metadata(capsys) -> None:
    exit_code = main(["suggest", "fast", "--format", "json"])

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    first = output[0]
    assert first["name"] == "fastapi"
    assert first["summary"] == (
        "FastAPI framework, high performance, easy to learn, fast to code, "
        "ready for production"
    )
    assert first["category"] == "web"
    assert first["project_url"] == "https://pypi.org/project/fastapi/"
    assert first["stars"] > 0
    assert first["forks"] > 0
    assert {"fastapi", "faster-whisper", "fasthtml", "fastmcp"} <= {
        package["name"] for package in output
    }


def test_compact_output_wraps_every_line_to_terminal_width() -> None:
    packages = (
        Package(
            name="pydantic-settings",
            summary="Application settings management powered by Pydantic.",
            category="configuration",
            project_url="https://pypi.org/project/pydantic-settings/",
        ),
        Package(
            name="python-dotenv",
            summary="Loads environment variables from local .env files.",
            category="configuration",
            project_url="https://pypi.org/project/python-dotenv/",
        ),
    )

    output = render_packages(packages, "table", terminal_width=32)

    assert all(len(line) <= 32 for line in output.splitlines())
    assert "pydantic-settings\n  [configuration]" in output
    assert "python-dotenv\n  [configuration]" in output


def test_wide_output_wraps_descriptions_and_includes_headers() -> None:
    packages = (
        Package(
            name="numpy",
            summary=(
                "Foundational multidimensional array and numerical computing library."
            ),
            category="data",
            project_url="https://pypi.org/project/numpy/",
        ),
    )

    output = render_packages(packages, "table", terminal_width=72, color=False)

    assert all(visible_len(line) <= 72 for line in output.splitlines())
    assert "UV-AIDE // PKG INTEL" in output
    assert "PACKAGE" in output
    assert "CATEGORY" in output
    assert "DESCRIPTION" in output
    assert "[▤ data]" in output


def test_wide_output_applies_tactical_green_ansi_when_color_enabled() -> None:
    packages = (
        Package(
            name="langchain",
            summary="Building applications with LLMs through composability.",
            category="ai",
            project_url="https://pypi.org/project/langchain/",
        ),
    )

    output = render_packages(
        packages,
        "table",
        terminal_width=88,
        query="lan",
        color=True,
    )

    assert all(visible_len(line) <= 88 for line in output.splitlines())
    assert "\033[1;38;5;120m" in output
    assert "Q: lan" in output
    assert "[◆ ai]" in output


def test_selector_highlights_selected_package_with_tactical_green_hud() -> None:
    packages = (
        Package(
            name="pandas",
            summary="Data analysis and manipulation library built around DataFrames.",
            category="data",
            project_url="https://pypi.org/project/pandas/",
        ),
        Package(
            name="python-dotenv",
            summary="Loads environment variables from local .env files.",
            category="configuration",
            project_url="https://pypi.org/project/python-dotenv/",
        ),
    )

    output = render_package_selector(
        packages,
        selected_index=1,
        terminal_width=96,
        query="p",
        color=True,
    )

    assert all(visible_len(line) <= 96 for line in output.splitlines())
    assert "\033[48;5;22;1;38;5;120m" in output
    assert "▸  python-dotenv" in output
    assert "·" in output
    assert "pandas" in output
    assert "[▤ data]" in output
    assert "\033[38;5;74m" in output
    assert "[▪ configuration]" in output
    assert "\033[22;48;5;22;38;5;143m" in output
    assert "UV-AIDE // PKG RADAR" in output
    assert "CMD: uv add python-dotenv" in output
    assert "02/02" in output
    assert "CATEGORY" in output
    assert "Loads environment variables" in output


def test_read_posix_key_handles_csi_ss3_tab_and_bare_escape() -> None:
    pty = pytest.importorskip("pty")
    termios = pytest.importorskip("termios")
    tty = pytest.importorskip("tty")

    sequences = [
        (b"\x1b[B", "down"),
        (b"\x1b[A", "up"),
        (b"\x1bOB", "down"),
        (b"\x1bOA", "up"),
        (b"\x1b[Z", "up"),
        (b"\x1b[H", "home"),
        (b"\x1b[F", "end"),
        (b"\t", "down"),
        (b"\x1b", "escape"),
        (b"\r", "enter"),
    ]
    master_fd, slave_fd = pty.openpty()
    old_attrs = termios.tcgetattr(slave_fd)
    try:
        tty.setcbreak(slave_fd, termios.TCSANOW)
        with os.fdopen(slave_fd, "rb", buffering=0, closefd=False) as slave_stream:
            for raw_bytes, expected in sequences:
                os.write(master_fd, raw_bytes)
                assert read_posix_key(slave_stream, manage_tty=False) == expected
    finally:
        termios.tcsetattr(slave_fd, termios.TCSANOW, old_attrs)
        os.close(master_fd)
        os.close(slave_fd)


def test_uvpy_add_list_renders_matching_dependency_info(capsys) -> None:
    exit_code = uvpy_main(["add", "py", "--list"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "pyarrow" in output
    assert "pydantic-ai" in output
    assert "pydantic-settings" in output
    assert "AI Agent Framework" in output


def test_uvpy_add_without_matches_reports_empty_result(capsys) -> None:
    exit_code = uvpy_main(["add", "zzz"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output == "No matching curated packages found.\n"


def test_uvpy_empty_completion_returns_first_five_packages(capsys) -> None:
    exit_code = uvpy_main(["_complete", "add", "--format", "names"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output == (
        "accelerate\n"
        "adbc-driver-postgresql\n"
        "adbc-driver-sqlite\n"
        "adlfs\n"
        "agno\n"
    )


def test_uvpy_completion_paginates_to_next_five_packages(capsys) -> None:
    exit_code = uvpy_main(
        [
            "_complete",
            "add",
            "--page",
            "1",
            "--page-size",
            "5",
            "--format",
            "names",
        ]
    )

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output == (
        "aiodns\n"
        "aiofiles\n"
        "aiohttp\n"
        "aiohttp-client-cache\n"
        "aiokafka\n"
    )


def test_uvpy_powershell_completion_format_returns_one_row_per_package(capsys) -> None:
    exit_code = uvpy_main(
        ["_complete", "add", "py", "--format", "powershell"]
    )

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output.splitlines() == [
        "pyarrow\tdata\tPython library for Apache Arrow",
        (
            "pyautogen\tai\tA programming framework for agentic AI. Proxy package "
            "for autogen-agentchat."
        ),
        "pydantic\tdata\tData validation using Python type hints",
        "pydantic-ai\tai\tAI Agent Framework, the Pydantic way",
        "pydantic-settings\tconfiguration\tSettings management using Pydantic",
    ]


def test_uvpy_fish_completion_format_returns_described_rows(capsys) -> None:
    exit_code = uvpy_main(["_complete", "add", "py", "--format", "fish"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "pydantic-ai\tai: AI Agent Framework" in output
    assert "pydantic-settings\tconfiguration: Settings management" in output


def test_uvpy_zsh_completion_format_returns_described_rows(capsys) -> None:
    exit_code = uvpy_main(["_complete", "add", "py", "--format", "zsh"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "pydantic-ai:ai: AI Agent Framework" in output
    assert "pydantic-settings:configuration: Settings management" in output


def test_uvpy_powershell_completion_registers_add_completer(capsys) -> None:
    exit_code = uvpy_main(["completion", "powershell"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "Register-ArgumentCompleter -Native -CommandName uvpy,uv" in output
    assert "$uvpyCommand _complete add" in output
    assert "--page-size 5" in output
    assert "--format powershell" in output
