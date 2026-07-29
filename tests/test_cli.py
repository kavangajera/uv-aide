"""Tests for the uv-aide command-line interface."""

import json

from uv_aide.catalog import Package
from uv_aide.cli import main, render_package_selector, render_packages, uvpy_main


def test_suggest_table_explains_package(capsys) -> None:
    exit_code = main(["suggest", "langsmith"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "langsmith" in output
    assert "observability" in output
    assert "LangSmith" in output
    assert "Observability and Evaluation Platform" in output


def test_suggest_names_is_suitable_for_shell_completion(capsys) -> None:
    exit_code = main(["suggest", "sql", "--format", "names"])

    assert exit_code == 0
    assert capsys.readouterr().out == "sqlalchemy\nsqlglot\n"


def test_suggest_json_returns_structured_metadata(capsys) -> None:
    exit_code = main(["suggest", "fast", "--format", "json"])

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert output[0] == {
        "name": "fastapi",
        "summary": (
            "FastAPI framework, high performance, easy to learn, fast to code, "
            "ready for production"
        ),
        "category": "web",
        "project_url": "https://pypi.org/project/fastapi/",
    }
    assert {package["name"] for package in output} == {"fastapi", "fastmcp"}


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

    output = render_packages(packages, "table", terminal_width=72)

    assert all(len(line) <= 72 for line in output.splitlines())
    assert output.startswith("PACKAGE")
    assert "CATEGORY" in output
    assert "DESCRIPTION" in output


def test_selector_highlights_selected_package_with_blue_dot() -> None:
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

    output = render_package_selector(packages, selected_index=1, terminal_width=96)

    assert "\033[38;5;39m" in output
    assert "●  python-dotenv" in output
    assert "○  pandas" in output
    assert "CATEGORY" in output
    assert "Loads environment variables" in output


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
        "aiosqlite\n"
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
