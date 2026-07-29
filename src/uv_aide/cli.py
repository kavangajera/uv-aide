"""Command-line interface for uv-aide."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from uv_aide import __version__
from uv_aide.catalog import (
    DEFAULT_RESULT_LIMIT,
    Package,
    load_catalog,
    suggest_packages,
)
from uv_aide.shell_init import SUPPORTED_SHELLS, detect_shell, install_completion

OUTPUT_FORMATS = ("table", "names", "json")
COMPACT_LAYOUT_THRESHOLD = 72
MINIMUM_RENDER_WIDTH = 24
COLUMN_GAP = "  "
SELECTOR_FORMATS = ("selector", "table", "names", "json")
COMPLETION_FORMATS = ("names", "json", "powershell", "fish", "zsh")
COMPLETION_PAGE_SIZE = 5
SELECTOR_BLUE = "\033[38;5;39m"
SELECTOR_BOLD = "\033[1m"
SELECTOR_DIM = "\033[2m"
SELECTOR_RESET = "\033[0m"
SELECTOR_CLEAR_SCREEN = "\033[2J\033[H"
SELECTOR_HELP = "Up/Down switch  Enter choose  Esc cancel"


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        prog="uv-aide",
        description="Suggest curated Python dependencies for uv.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    suggest_parser = subparsers.add_parser(
        "suggest",
        help="Suggest packages matching a name prefix.",
    )
    suggest_parser.add_argument("query", help="Package-name prefix to search for.")
    suggest_parser.add_argument(
        "--format",
        choices=OUTPUT_FORMATS,
        default="table",
        help="Output format. Use 'names' for shell completion.",
    )
    suggest_parser.add_argument(
        "--limit",
        type=positive_integer,
        default=DEFAULT_RESULT_LIMIT,
        help=f"Maximum results to return (default: {DEFAULT_RESULT_LIMIT}).",
    )

    packages_parser = subparsers.add_parser(
        "packages",
        help="List every package in the curated catalog.",
    )
    packages_parser.add_argument(
        "--format",
        choices=OUTPUT_FORMATS,
        default="table",
        help="Output format.",
    )

    return parser


def build_uvpy_parser() -> argparse.ArgumentParser:
    """Build the uvpy parser."""
    parser = argparse.ArgumentParser(
        prog="uvpy",
        description="Fast dependency picker for uv projects.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    add_parser = subparsers.add_parser(
        "add",
        help="Pick a curated package matching a name prefix.",
    )
    add_parser.add_argument(
        "query",
        nargs="?",
        default="",
        help="Package-name prefix to search for.",
    )
    add_parser.add_argument(
        "--format",
        choices=SELECTOR_FORMATS,
        default="selector",
        help="Output format. Use 'selector' for the blue interactive picker.",
    )
    add_parser.add_argument(
        "--list",
        action="store_true",
        help="Show all matching packages as an info table.",
    )
    add_parser.add_argument(
        "--limit",
        type=positive_integer,
        default=DEFAULT_RESULT_LIMIT,
        help=f"Maximum results to return (default: {DEFAULT_RESULT_LIMIT}).",
    )

    completion_parser = subparsers.add_parser(
        "completion",
        help="Print shell completion setup scripts.",
    )
    completion_subparsers = completion_parser.add_subparsers(
        dest="shell",
        required=True,
    )
    completion_subparsers.add_parser(
        "powershell",
        help="Print the PowerShell completion registration script.",
    )

    init_parser = subparsers.add_parser(
        "init",
        help="Install uv-aide completion into your shell profile.",
    )
    init_parser.add_argument(
        "--shell",
        choices=("auto", *SUPPORTED_SHELLS),
        default="auto",
        help="Shell to configure (default: auto).",
    )
    init_parser.add_argument(
        "--profile",
        type=Path,
        help="Profile file to update. Defaults to the detected shell profile.",
    )
    init_parser.add_argument(
        "--yes",
        action="store_true",
        help="Update the profile without prompting.",
    )
    init_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would change without writing the profile.",
    )
    init_parser.add_argument(
        "--tab-ui",
        action="store_true",
        help="Use a table-style Tab picker for uv add in PowerShell.",
    )

    internal_complete_parser = subparsers.add_parser(
        "_complete",
        help=argparse.SUPPRESS,
    )
    internal_complete_subparsers = internal_complete_parser.add_subparsers(
        dest="complete_command",
        required=True,
    )
    complete_add_parser = internal_complete_subparsers.add_parser(
        "add",
        help=argparse.SUPPRESS,
    )
    complete_add_parser.add_argument(
        "query",
        nargs="?",
        default="",
        help=argparse.SUPPRESS,
    )
    complete_add_parser.add_argument(
        "--format",
        choices=COMPLETION_FORMATS,
        default="json",
        help=argparse.SUPPRESS,
    )
    complete_add_parser.add_argument(
        "--page",
        type=non_negative_integer,
        default=0,
        help=argparse.SUPPRESS,
    )
    complete_add_parser.add_argument(
        "--page-size",
        type=positive_integer,
        default=COMPLETION_PAGE_SIZE,
        help=argparse.SUPPRESS,
    )

    return parser


def positive_integer(value: str) -> int:
    """Parse a positive integer for argparse."""
    parsed_value = int(value)
    if parsed_value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed_value


def non_negative_integer(value: str) -> int:
    """Parse a non-negative integer for argparse."""
    parsed_value = int(value)
    if parsed_value < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed_value


def complete_packages(
    query: str,
    *,
    page: int = 0,
    page_size: int = COMPLETION_PAGE_SIZE,
) -> tuple[Package, ...]:
    """Return one alphabetical page of package completions."""
    if page < 0:
        raise ValueError("The completion page must be zero or greater")
    if page_size < 1:
        raise ValueError("The completion page size must be at least 1")

    limit = (page + 1) * page_size
    matches = suggest_packages(query, limit=limit)
    start_index = page * page_size
    return matches[start_index:limit]


def render_powershell_completion_items(packages: Sequence[Package]) -> str:
    """Render completion metadata in a PowerShell-friendly row format."""
    rows: list[str] = []
    for package in packages:
        summary = package.summary.replace("\t", " ").replace("\n", " ")
        category = package.category.replace("\t", " ").replace("\n", " ")
        rows.append(f"{package.name}\t{category}\t{summary}")
    return "\n".join(rows)


def render_fish_completion_items(packages: Sequence[Package]) -> str:
    """Render completion metadata in fish's completion format."""
    rows: list[str] = []
    for package in packages:
        summary = package.summary.replace("\t", " ").replace("\n", " ")
        category = package.category.replace("\t", " ").replace("\n", " ")
        rows.append(f"{package.name}\t{category}: {summary}")
    return "\n".join(rows)


def render_zsh_completion_items(packages: Sequence[Package]) -> str:
    """Render completion metadata as zsh word:description pairs."""
    rows: list[str] = []
    for package in packages:
        summary = package.summary.replace("\n", " ").replace(":", "\\:")
        category = package.category.replace("\n", " ").replace(":", "\\:")
        rows.append(f"{package.name}:{category}: {summary}")
    return "\n".join(rows)


def quote_powershell_string(value: str) -> str:
    """Quote a string for single-quoted PowerShell literals."""
    escaped_value = value.replace("'", "''")
    return f"'{escaped_value}'"


def render_powershell_completion(command_path: str = "uvpy") -> str:
    """Render a PowerShell completion registration script for uvpy."""
    uvpy_command = quote_powershell_string(str(Path(command_path).resolve()))
    parts = (
        "Register-ArgumentCompleter -Native -CommandName uvpy,uv -ScriptBlock {",
        "param($wordToComplete, $commandAst, $cursorPosition);",
        f"$uvpyCommand = {uvpy_command};",
        "$elements = @($commandAst.CommandElements | ForEach-Object {",
        "$_.Extent.Text",
        "});",
        "if ($elements.Count -lt 2 -or $elements[1] -ne 'add') { return };",
        "if (-not $global:UvpyCompletionState) {",
        "$global:UvpyCompletionState = @{ Key = ''; Page = 0 }",
        "};",
        "$linePrefix = $commandAst.Extent.Text;",
        '$key = "$linePrefix|$wordToComplete";',
        "if ($global:UvpyCompletionState.Key -eq $key) {",
        "$global:UvpyCompletionState.Page += 1",
        "} else {",
        "$global:UvpyCompletionState.Key = $key;",
        "$global:UvpyCompletionState.Page = 0",
        "};",
        "$page = $global:UvpyCompletionState.Page;",
        "$items = @(& $uvpyCommand _complete add $wordToComplete",
        "--page $page --page-size 5 --format powershell);",
        "if ($items.Count -eq 0 -and $page -gt 0) {",
        "$global:UvpyCompletionState.Page = 0;",
        "$items = @(& $uvpyCommand _complete add $wordToComplete",
        "--page 0 --page-size 5 --format powershell)",
        "};",
        "foreach ($item in $items) {",
        '$columns = $item -split "`t", 3;',
        "if ($columns.Count -lt 3) { continue };",
        "$name = $columns[0];",
        "$category = $columns[1];",
        "$summary = $columns[2];",
        '$tooltip = "$($category): $($summary)";',
        '$listText = "{0,-18} {1,-14} {2}" -f',
        "$name, $category, $summary;",
        "[System.Management.Automation.CompletionResult]::new(",
        "$name, $listText, 'ParameterValue', $tooltip",
        ")",
        "}",
        "}",
    )
    return " ".join(parts)


def render_packages(
    packages: Sequence[Package],
    output_format: str,
    *,
    terminal_width: int | None = None,
) -> str:
    """Render packages for a developer or shell integration."""
    if output_format == "json":
        return json.dumps(
            [package.as_dict() for package in packages],
            indent=2,
        )

    if output_format == "names":
        return "\n".join(package.name for package in packages)

    if not packages:
        return "No matching curated packages found."

    width = terminal_width or shutil.get_terminal_size(fallback=(80, 24)).columns
    width = max(width, MINIMUM_RENDER_WIDTH)

    if width < COMPACT_LAYOUT_THRESHOLD:
        return render_compact_packages(packages, width)

    return render_package_table(packages, width)


def render_compact_packages(packages: Sequence[Package], width: int) -> str:
    """Render readable package blocks in a narrow terminal."""
    blocks: list[str] = []
    description_width = width - len(COLUMN_GAP)

    for package in packages:
        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        )
        block_lines = [
            package.name,
            f"{COLUMN_GAP}[{package.category}]",
            *(f"{COLUMN_GAP}{line}" for line in description_lines),
        ]
        blocks.append("\n".join(block_lines))

    return "\n\n".join(blocks)


def render_package_table(packages: Sequence[Package], width: int) -> str:
    """Render a wrapped package table that fits a wide terminal."""
    name_width = max(len("PACKAGE"), *(len(package.name) for package in packages))
    category_width = max(
        len("CATEGORY"),
        *(len(package.category) for package in packages),
    )
    description_width = (
        width - name_width - category_width - (2 * len(COLUMN_GAP))
    )
    header = (
        f"{'PACKAGE':<{name_width}}"
        f"{COLUMN_GAP}"
        f"{'CATEGORY':<{category_width}}"
        f"{COLUMN_GAP}"
        "DESCRIPTION"
    )
    separator = "-" * min(len(header), width)
    lines = [header, separator]

    for package in packages:
        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        )
        lines.append(
            f"{package.name:<{name_width}}"
            f"{COLUMN_GAP}"
            f"{package.category:<{category_width}}"
            f"{COLUMN_GAP}"
            f"{description_lines[0]}"
        )
        continuation_prefix = (
            f"{'':<{name_width}}"
            f"{COLUMN_GAP}"
            f"{'':<{category_width}}"
            f"{COLUMN_GAP}"
        )
        lines.extend(
            f"{continuation_prefix}{description_line}"
            for description_line in description_lines[1:]
        )

    return "\n".join(lines)


def render_package_selector(
    packages: Sequence[Package],
    selected_index: int,
    *,
    terminal_width: int | None = None,
) -> str:
    """Render an ANSI package picker with a blue selected row."""
    if not packages:
        return "No matching curated packages found."

    width = terminal_width or shutil.get_terminal_size(fallback=(92, 24)).columns
    width = max(width, MINIMUM_RENDER_WIDTH)
    selected_index = max(0, min(selected_index, len(packages) - 1))

    title = f"{SELECTOR_BLUE}{SELECTOR_BOLD}Select dependency{SELECTOR_RESET}"
    help_text = f"{SELECTOR_DIM}{SELECTOR_HELP}{SELECTOR_RESET}"
    lines = [title, help_text, ""]

    if width < COMPACT_LAYOUT_THRESHOLD:
        lines.extend(render_compact_selector(packages, selected_index, width))
    else:
        lines.extend(render_selector_table(packages, selected_index, width))

    return "\n".join(lines)


def render_compact_selector(
    packages: Sequence[Package],
    selected_index: int,
    width: int,
) -> list[str]:
    """Render selector rows for narrow terminals."""
    lines: list[str] = []
    description_width = max(width - 4, 1)

    for index, package in enumerate(packages):
        selected = index == selected_index
        icon = "●" if selected else "○"
        row_color = SELECTOR_BLUE if selected else ""
        row_reset = SELECTOR_RESET if selected else ""
        lines.append(f"{row_color}{icon} {package.name}{row_reset}")
        lines.append(f"  {SELECTOR_DIM}[{package.category}]{SELECTOR_RESET}")
        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        )
        lines.extend(f"  {line}" for line in description_lines)

    return lines


def render_selector_table(
    packages: Sequence[Package],
    selected_index: int,
    width: int,
) -> list[str]:
    """Render selector rows as an info table."""
    icon_width = 1
    name_width = max(len("PACKAGE"), *(len(package.name) for package in packages))
    category_width = max(
        len("CATEGORY"),
        *(len(package.category) for package in packages),
    )
    description_width = max(
        width
        - icon_width
        - name_width
        - category_width
        - (3 * len(COLUMN_GAP)),
        1,
    )
    header = (
        f"{'':<{icon_width}}"
        f"{COLUMN_GAP}"
        f"{'PACKAGE':<{name_width}}"
        f"{COLUMN_GAP}"
        f"{'CATEGORY':<{category_width}}"
        f"{COLUMN_GAP}"
        "DESCRIPTION"
    )
    lines = [f"{SELECTOR_DIM}{header}{SELECTOR_RESET}"]

    for index, package in enumerate(packages):
        selected = index == selected_index
        icon = "●" if selected else "○"
        row_color = SELECTOR_BLUE if selected else ""
        row_reset = SELECTOR_RESET if selected else ""
        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        ) or [""]
        prefix = (
            f"{icon:<{icon_width}}"
            f"{COLUMN_GAP}"
            f"{package.name:<{name_width}}"
            f"{COLUMN_GAP}"
            f"{package.category:<{category_width}}"
            f"{COLUMN_GAP}"
        )
        lines.append(f"{row_color}{prefix}{description_lines[0]}{row_reset}")
        continuation_prefix = (
            f"{'':<{icon_width}}"
            f"{COLUMN_GAP}"
            f"{'':<{name_width}}"
            f"{COLUMN_GAP}"
            f"{'':<{category_width}}"
            f"{COLUMN_GAP}"
        )
        lines.extend(
            f"{row_color}{continuation_prefix}{description_line}{row_reset}"
            for description_line in description_lines[1:]
        )

    return lines


def select_package(
    packages: Sequence[Package],
    *,
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
) -> Package | None:
    """Let the developer choose a package in a terminal UI."""
    if not packages:
        return None

    selected_index = 0
    output_stream.write(SELECTOR_CLEAR_SCREEN)
    output_stream.write(render_package_selector(packages, selected_index))
    output_stream.flush()

    while True:
        key = read_key(input_stream)
        if key in {"enter", "\n", "\r"}:
            return packages[selected_index]
        if key in {"escape", "\x03"}:
            return None
        if key == "up":
            selected_index = (selected_index - 1) % len(packages)
        elif key == "down":
            selected_index = (selected_index + 1) % len(packages)
        else:
            continue

        output_stream.write(SELECTOR_CLEAR_SCREEN)
        output_stream.write(render_package_selector(packages, selected_index))
        output_stream.flush()


def read_key(input_stream: TextIO) -> str:
    """Read a single navigation key from a terminal."""
    if os.name == "nt":
        return read_windows_key()

    return read_posix_key(input_stream)


def read_windows_key() -> str:
    """Read one Windows console key."""
    import msvcrt

    character = msvcrt.getwch()
    if character in {"\x00", "\xe0"}:
        key = msvcrt.getwch()
        if key == "H":
            return "up"
        if key == "P":
            return "down"
        return key
    if character == "\r":
        return "enter"
    if character == "\x1b":
        return "escape"
    return character


def read_posix_key(input_stream: TextIO) -> str:
    """Read one POSIX terminal key."""
    import termios
    import tty

    file_descriptor = input_stream.fileno()
    old_settings = termios.tcgetattr(file_descriptor)
    try:
        tty.setraw(file_descriptor)
        character = input_stream.read(1)
        if character == "\x1b":
            sequence = input_stream.read(2)
            if sequence == "[A":
                return "up"
            if sequence == "[B":
                return "down"
            return "escape"
        if character in {"\n", "\r"}:
            return "enter"
        return character
    finally:
        termios.tcsetattr(file_descriptor, termios.TCSADRAIN, old_settings)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the uv-aide CLI."""
    parser = build_parser()
    arguments = parser.parse_args(argv)

    if arguments.command == "suggest":
        packages = suggest_packages(arguments.query, limit=arguments.limit)
        print(render_packages(packages, arguments.format))
        return 0

    packages = load_catalog()
    print(render_packages(packages, arguments.format))
    return 0


def uvpy_main(argv: Sequence[str] | None = None) -> int:
    """Run the uvpy CLI."""
    parser = build_uvpy_parser()
    arguments = parser.parse_args(argv)

    if arguments.command == "completion":
        print(render_powershell_completion(sys.argv[0]))
        return 0

    if arguments.command == "init":
        shell = detect_shell() if arguments.shell == "auto" else arguments.shell
        result = install_completion(
            shell=shell,
            profile_path=arguments.profile,
            yes=arguments.yes,
            dry_run=arguments.dry_run,
            command_path=sys.argv[0],
            tab_ui=arguments.tab_ui,
        )
        print(f"{result.message} ({result.shell}: {result.profile_path})")
        if result.changed and not arguments.dry_run:
            print("Restart your shell, then try: uv add fast<Tab> py<Tab>")
        failed_messages = {
            "Cancelled.",
            "Refusing to edit a shell profile without --yes.",
        }
        if result.message in failed_messages:
            return 1
        return 0

    if arguments.command == "_complete":
        packages = complete_packages(
            arguments.query,
            page=arguments.page,
            page_size=arguments.page_size,
        )
        if arguments.format == "powershell":
            print(render_powershell_completion_items(packages))
            return 0
        if arguments.format == "fish":
            print(render_fish_completion_items(packages))
            return 0
        if arguments.format == "zsh":
            print(render_zsh_completion_items(packages))
            return 0
        print(render_packages(packages, arguments.format))
        return 0

    packages = suggest_packages(arguments.query, limit=arguments.limit)
    output_format = "table" if arguments.list else arguments.format

    if output_format != "selector":
        print(render_packages(packages, output_format))
        return 0

    if not packages:
        print(render_packages(packages, "table"))
        return 0

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(render_packages(packages, "table"))
        return 0

    selected_package = select_package(packages)
    if selected_package is None:
        print("\nCancelled.")
        return 130

    print(f"\nuv add {selected_package.name}")
    return 0
