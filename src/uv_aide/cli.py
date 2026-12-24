"""Command-line interface for uv-aide."""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from uv_aide import __version__
from uv_aide.ai_search import DEFAULT_AI_LIMIT, ai_search_packages, format_popularity
from uv_aide.catalog import (
    DEFAULT_RESULT_LIMIT,
    Package,
    load_catalog,
    suggest_packages,
)
from uv_aide.shell_init import SUPPORTED_SHELLS, detect_shell, install_completion
from uv_aide.system_check import (
    DEFAULT_AI_BASE_URL,
    DEFAULT_AI_MODEL,
    DEFAULT_AI_PORT,
    EligibilityReport,
    check_server_online,
    detect_system_specs,
    evaluate_eligibility,
    server_log_path,
    server_pid_path,
)

OUTPUT_FORMATS = ("table", "names", "json")
COMPACT_LAYOUT_THRESHOLD = 72
MINIMUM_RENDER_WIDTH = 24
COLUMN_GAP = "  "
SELECTOR_FORMATS = ("selector", "table", "names", "json")
COMPLETION_FORMATS = ("names", "json", "powershell", "fish", "zsh")
COMPLETION_PAGE_SIZE = 5
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# Tactical Phosphor (military green HUD) 256-color palette
HUD_RESET = "\033[0m"
HUD_BORDER = "\033[38;5;65m"
HUD_TITLE = "\033[1;38;5;120m"
HUD_ACCENT = "\033[38;5;143m"
HUD_NAME = "\033[1;38;5;114m"
HUD_TEXT = "\033[38;5;108m"
HUD_AI_ICON = "\033[1;38;5;44m"
HUD_AI_QUERY = "\033[1;38;5;156m"
HUD_WARN = "\033[38;5;203m"
HUD_SELECTED_BG = "\033[48;5;22m"
HUD_SELECTED_FG = "\033[48;5;22;1;38;5;120m"
HUD_SELECTED_TEXT = "\033[22;48;5;22;38;5;150m"
SELECTOR_CLEAR_SCREEN = "\033[2J\033[H"
ALT_SCREEN_ENTER = "\033[?1049h\033[?25l"
ALT_SCREEN_EXIT = "\033[?25h\033[?1049l"
MIN_DESCRIPTION_WIDTH = 18
MAX_RENDER_WIDTH = 108

# Unique single-column tactical glyph + 256-color code per catalog category
CATEGORY_STYLES: dict[str, tuple[str, int]] = {
    "ai": ("◆", 120),
    "ml": ("◈", 48),
    "nlp": ("✦", 156),
    "vector": ("△", 44),
    "data": ("▤", 74),
    "database": ("≡", 39),
    "search": ("⌖", 221),
    "web": ("◎", 81),
    "networking": ("⇄", 73),
    "cloud": ("▲", 117),
    "security": ("❖", 203),
    "observability": ("◐", 214),
    "evaluation": ("✓", 179),
    "testing": ("✧", 220),
    "quality": ("★", 149),
    "cli": ("❯", 154),
    "workflow": ("↻", 176),
    "integration": ("⊞", 141),
    "configuration": ("▪", 143),
    "docs": ("☰", 186),
    "visualization": ("◢", 210),
    "scientific": ("∆", 115),
    "geospatial": ("⊕", 78),
    "apps": ("▣", 110),
    "packaging": ("▫", 180),
    "media": ("▷", 204),
    "finance": ("¤", 222),
    "blockchain": ("◇", 135),
    "scraping": ("↓", 209),
    "utility": ("∙", 109),
    "general": ("○", 108),
}
DEFAULT_CATEGORY_STYLE = ("○", 108)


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
        help="Output format. Use 'selector' for the tactical green picker.",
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
    add_parser.add_argument(
        "--pick",
        action="store_true",
        help=argparse.SUPPRESS,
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
        default=True,
        help="Enable the tactical Tab picker HUD for uv add (default).",
    )
    init_parser.add_argument(
        "--no-tab-ui",
        action="store_false",
        dest="tab_ui",
        help="Use plain shell completion instead of the tactical Tab HUD.",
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

    ai_parser = subparsers.add_parser(
        "ai",
        help="AI-assisted dependency search and local MLX server controls.",
    )
    ai_subparsers = ai_parser.add_subparsers(dest="ai_command", required=True)

    ai_status_parser = ai_subparsers.add_parser(
        "status",
        help="Check hardware specs, 16GB RAM gate, and AI server status.",
    )
    ai_status_parser.add_argument(
        "--base-url",
        default=os.environ.get("UVPY_AI_URL", DEFAULT_AI_BASE_URL),
        help="OpenAI-compatible server base URL.",
    )
    ai_status_parser.add_argument(
        "--model",
        default=os.environ.get("UVPY_AI_MODEL", DEFAULT_AI_MODEL),
        help="Model identifier to check/launch.",
    )

    ai_start_parser = ai_subparsers.add_parser(
        "start",
        help="Verify specs and start the local mlx_lm.server.",
    )
    ai_start_parser.add_argument(
        "--model",
        default=os.environ.get("UVPY_AI_MODEL", DEFAULT_AI_MODEL),
        help=f"MLX model to serve (default: {DEFAULT_AI_MODEL}).",
    )
    ai_start_parser.add_argument(
        "--port",
        type=positive_integer,
        default=DEFAULT_AI_PORT,
        help=f"Local port for mlx_lm.server (default: {DEFAULT_AI_PORT}).",
    )
    ai_start_parser.add_argument(
        "--yes",
        action="store_true",
        help="Allow installing mlx-lm without prompting when eligible.",
    )
    ai_start_parser.add_argument(
        "--no-thinking",
        action="store_true",
        help="Start mlx_lm.server with enable_thinking set to false.",
    )
    ai_start_parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Return immediately without waiting for the server health check.",
    )

    ai_subparsers.add_parser(
        "stop",
        help="Stop the mlx_lm.server started by uvpy.",
    )

    ai_search_parser = ai_subparsers.add_parser(
        "search",
        help="Search the top 5 relevant packages using AI + fast catalog tools.",
    )
    ai_search_parser.add_argument(
        "query",
        nargs="*",
        help="Natural-language dependency intent (prompts if omitted).",
    )
    ai_search_parser.add_argument(
        "--limit",
        type=positive_integer,
        default=DEFAULT_AI_LIMIT,
        help=f"Maximum recommendations (default: {DEFAULT_AI_LIMIT}).",
    )
    ai_search_parser.add_argument(
        "--base-url",
        default=os.environ.get("UVPY_AI_URL", DEFAULT_AI_BASE_URL),
        help="OpenAI-compatible server base URL.",
    )
    ai_search_parser.add_argument(
        "--model",
        default=os.environ.get("UVPY_AI_MODEL", DEFAULT_AI_MODEL),
        help="Model identifier to send in requests.",
    )
    ai_search_parser.add_argument(
        "-t",
        "--think",
        action="store_true",
        help="Enable Qwen thinking mode (slower, deeper reasoning).",
    )
    ai_search_parser.add_argument(
        "-r",
        "--rag",
        action="store_true",
        help="Use semantic cosine RAG (BAAI/bge-small-en-v1.5 via fastembed).",
    )
    ai_search_parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Skip the LLM and run offline hybrid search only.",
    )
    ai_search_parser.add_argument(
        "-l",
        "--list",
        action="store_true",
        help="Print results as a static tactical table instead of picker.",
    )
    ai_search_parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output.",
    )

    rag_parser = subparsers.add_parser(
        "rag",
        help="Shortcut for `uvpy ai search --rag` (semantic RAG + AI HUD).",
    )
    rag_parser.add_argument(
        "query",
        nargs="*",
        help="Natural-language dependency intent (opens HUD if omitted).",
    )
    rag_parser.add_argument(
        "--limit",
        type=positive_integer,
        default=DEFAULT_AI_LIMIT,
        help=f"Maximum recommendations (default: {DEFAULT_AI_LIMIT}).",
    )
    rag_parser.add_argument(
        "--base-url",
        default=os.environ.get("UVPY_AI_URL", DEFAULT_AI_BASE_URL),
        help="OpenAI-compatible server base URL.",
    )
    rag_parser.add_argument(
        "--model",
        default=os.environ.get("UVPY_AI_MODEL", DEFAULT_AI_MODEL),
        help="Model identifier to send in requests.",
    )
    rag_parser.add_argument(
        "-t",
        "--think",
        action="store_true",
        help="Enable Qwen thinking mode (slower, deeper reasoning).",
    )
    rag_parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Run semantic cosine RAG + stars/forks without calling the LLM.",
    )
    rag_parser.add_argument(
        "-l",
        "--list",
        action="store_true",
        help="Print results as a static tactical table instead of picker.",
    )
    rag_parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output.",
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


def should_use_color(
    color: bool | None = None,
    stream: TextIO | None = None,
) -> bool:
    """Return True when ANSI tactical styling should be emitted."""
    if color is not None:
        return color
    if "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
        return False
    target = sys.stdout if stream is None else stream
    return bool(getattr(target, "isatty", lambda: False)())


def paint(text: str, code: str, enabled: bool) -> str:
    """Wrap text with an ANSI SGR code when color output is enabled."""
    if not enabled or not text:
        return text
    return f"{code}{text}{HUD_RESET}"


def visible_len(text: str) -> int:
    """Return the printable character length without ANSI escape sequences."""
    return len(ANSI_ESCAPE_RE.sub("", text))


def clamp_text(text: str, max_width: int) -> str:
    """Truncate plain text with an ellipsis when it exceeds max_width."""
    if max_width < 1:
        return ""
    if len(text) <= max_width:
        return text
    if max_width == 1:
        return text[:1]
    return f"{text[: max_width - 1]}…"


def format_badge_plain(label: str) -> str:
    """Format a bracketed tactical HUD badge."""
    return f"[ {label} ]"


def format_hud_top(
    width: int,
    title: str,
    badges: Sequence[str],
    *,
    color: bool,
) -> str:
    """Render the top tactical box border with title and right-aligned badges."""
    left_plain = f"┌─{format_badge_plain(title)}"
    right_items = [format_badge_plain(badge) for badge in badges if badge]
    right_plain = "─".join(right_items)
    right_segment = f"{right_plain}─┐" if right_plain else "┐"

    min_fill = 1
    if len(left_plain) + min_fill + len(right_segment) > width:
        right_segment = "┐"
    if len(left_plain) + len(right_segment) > width:
        available = max(width - len("┌─[  ]─┐"), 1)
        left_plain = f"┌─{format_badge_plain(clamp_text(title, available))}"
        right_segment = "┐"

    fill_len = max(width - len(left_plain) - len(right_segment), 0)
    fill = "─" * fill_len

    if not color:
        return f"{left_plain}{fill}{right_segment}"

    parts = [
        paint("┌─[ ", HUD_BORDER, True),
        paint(left_plain[4:-2], HUD_TITLE, True),
        paint(" ]", HUD_BORDER, True),
        paint(fill, HUD_BORDER, True),
    ]
    if right_segment != "┐":
        badge_parts: list[str] = []
        for index, badge in enumerate(badges):
            if not badge:
                continue
            if index:
                badge_parts.append(paint("─", HUD_BORDER, True))
            if badge == "AI:ON":
                b_color = HUD_TITLE
            elif badge == "RAG:ON":
                b_color = HUD_AI_ICON
            elif badge in {"AI:OFF", "RAG:OFF"}:
                b_color = "\033[38;5;242m"
            else:
                b_color = HUD_ACCENT
            badge_parts.append(paint("[ ", HUD_BORDER, True))
            badge_parts.append(paint(badge, b_color, True))
            badge_parts.append(paint(" ]", HUD_BORDER, True))
        parts.extend(badge_parts)
        parts.append(paint("─┐", HUD_BORDER, True))
    else:
        parts.append(paint("┐", HUD_BORDER, True))
    return "".join(parts)


def format_hud_bottom(
    width: int,
    left_badges: Sequence[str],
    right_badge: str = "",
    *,
    color: bool,
) -> str:
    """Render the bottom tactical box border with key hints and status."""
    left_items = [format_badge_plain(badge) for badge in left_badges if badge]
    left_plain = f"└─{'─'.join(left_items)}" if left_items else "└"
    right_segment = f"{format_badge_plain(right_badge)}─┘" if right_badge else "┘"

    if len(left_plain) + 1 + len(right_segment) > width:
        left_items = left_items[:2]
        left_plain = f"└─{'─'.join(left_items)}" if left_items else "└"
    if len(left_plain) + 1 + len(right_segment) > width:
        left_plain = "└"
    if len(left_plain) + len(right_segment) > width:
        available = max(width - 6, 1)
        right_segment = (
            f"{format_badge_plain(clamp_text(right_badge, available))}─┘"
            if right_badge
            else "┘"
        )

    fill_len = max(width - len(left_plain) - len(right_segment), 0)
    fill = "─" * fill_len

    if not color:
        return f"{left_plain}{fill}{right_segment}"

    parts: list[str] = []
    if left_plain == "└":
        parts.append(paint("└", HUD_BORDER, True))
    else:
        parts.append(paint("└─", HUD_BORDER, True))
        shown = left_items
        raw_labels = [badge for badge in left_badges if badge][: len(shown)]
        for index, label in enumerate(raw_labels):
            if index:
                parts.append(paint("─", HUD_BORDER, True))
            parts.append(paint("[ ", HUD_BORDER, True))
            parts.append(paint(label, HUD_TEXT, True))
            parts.append(paint(" ]", HUD_BORDER, True))
    parts.append(paint(fill, HUD_BORDER, True))
    if right_badge and right_segment != "┘":
        trimmed = right_segment[2:-4]
        parts.append(paint("[ ", HUD_BORDER, True))
        parts.append(paint(trimmed, HUD_TITLE, True))
        parts.append(paint(" ]─┘", HUD_BORDER, True))
    else:
        parts.append(paint("┘", HUD_BORDER, True))
    return "".join(parts)


def format_hud_divider(width: int, *, color: bool) -> str:
    """Render an interior horizontal tactical frame divider."""
    line = f"├{'─' * max(width - 2, 0)}┤"
    return paint(line, HUD_BORDER, color)


def format_hud_row(
    content: str,
    width: int,
    *,
    color: bool,
    selected: bool = False,
) -> str:
    """Render a bordered row padded cleanly to the exact frame width."""
    inner_width = max(width - 4, 1)
    pad_len = max(inner_width - visible_len(content), 0)
    padding = " " * pad_len

    if not color:
        return f"│ {content}{padding} │"

    left_edge = paint("│", HUD_BORDER, True)
    right_edge = paint("│", HUD_BORDER, True)
    if selected:
        return (
            f"{left_edge}"
            f"{HUD_SELECTED_BG} {content}{padding} {HUD_RESET}"
            f"{right_edge}"
        )
    return f"{left_edge} {content}{padding} {right_edge}"


def format_target_count(count: int) -> str:
    """Format a zero-padded tactical match counter."""
    noun = "TARGET" if count == 1 else "TARGETS"
    return f"{count:02d} {noun}"


def category_style(category: str) -> tuple[str, int]:
    """Return the unique tactical icon and ANSI 256-color for a category."""
    return CATEGORY_STYLES.get(category.lower(), DEFAULT_CATEGORY_STYLE)


def format_category_badge(category: str) -> str:
    """Format a category label with its unique single-column tactical icon."""
    icon, _ = category_style(category)
    return f"[{icon} {category}]"


def paint_category(
    badge: str,
    category: str,
    *,
    color: bool,
    selected: bool = False,
) -> str:
    """Colorize a category badge with its own distinct color code."""
    if not color:
        return badge
    _, color_code = category_style(category)
    if selected:
        return f"\033[22;48;5;22;38;5;{color_code}m{badge}"
    return f"\033[38;5;{color_code}m{badge}{HUD_RESET}"


def render_packages(
    packages: Sequence[Package],
    output_format: str,
    *,
    terminal_width: int | None = None,
    query: str = "",
    color: bool | None = None,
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

    use_color = should_use_color(color)
    width = terminal_width or shutil.get_terminal_size(fallback=(88, 24)).columns
    width = max(width, MINIMUM_RENDER_WIDTH)
    if terminal_width is None:
        width = min(width, MAX_RENDER_WIDTH)

    if width < COMPACT_LAYOUT_THRESHOLD:
        return render_compact_packages(packages, width, color=use_color)

    return render_package_table(packages, width, query=query, color=use_color)


def render_compact_packages(
    packages: Sequence[Package],
    width: int,
    *,
    color: bool = False,
) -> str:
    """Render readable package blocks in a narrow terminal."""
    blocks: list[str] = []
    description_width = max(width - len(COLUMN_GAP), 1)

    for package in packages:
        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        )
        name_line = paint(clamp_text(package.name, width), HUD_NAME, color)
        raw_tag = (
            format_category_badge(package.category)
            if color
            else f"[{package.category}]"
        )
        tag = clamp_text(raw_tag, description_width)
        category_line = (
            f"{COLUMN_GAP}"
            f"{paint_category(tag, package.category, color=color)}"
        )
        desc_lines = [
            f"{COLUMN_GAP}{paint(clamp_text(line, description_width), HUD_TEXT, color)}"
            for line in description_lines
        ]
        block_lines = [name_line, category_line, *desc_lines]
        blocks.append("\n".join(block_lines))

    return "\n\n".join(blocks)


def render_package_table(
    packages: Sequence[Package],
    width: int,
    *,
    query: str = "",
    color: bool = False,
) -> str:
    """Render a wrapped tactical package table that fits a wide terminal."""
    inner_width = width - 4
    name_width = max(len("PACKAGE"), *(len(package.name) for package in packages))
    category_width = max(
        len("CATEGORY"),
        *(len(format_category_badge(package.category)) for package in packages),
    )
    description_width = (
        inner_width - name_width - category_width - (2 * len(COLUMN_GAP))
    )
    if description_width < MIN_DESCRIPTION_WIDTH:
        return render_compact_packages(packages, width, color=color)

    badges = [format_target_count(len(packages))]
    if query:
        badges.insert(0, f"Q: {query}")

    header_plain = (
        f"{'PACKAGE':<{name_width}}"
        f"{COLUMN_GAP}"
        f"{'CATEGORY':<{category_width}}"
        f"{COLUMN_GAP}"
        "DESCRIPTION"
    )
    lines = [
        format_hud_top(width, "UV-AIDE // PKG INTEL", badges, color=color),
        format_hud_row(
            paint(header_plain, HUD_ACCENT, color),
            width,
            color=color,
        ),
        format_hud_divider(width, color=color),
    ]

    continuation_prefix = " " * (
        name_width + category_width + (2 * len(COLUMN_GAP))
    )
    for package in packages:
        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        ) or [""]
        tag = format_category_badge(package.category)
        name_cell = paint(f"{package.name:<{name_width}}", HUD_NAME, color)
        tag_cell = paint_category(
            f"{tag:<{category_width}}",
            package.category,
            color=color,
        )
        first_desc = paint(description_lines[0], HUD_TEXT, color)
        lines.append(
            format_hud_row(
                f"{name_cell}{COLUMN_GAP}{tag_cell}{COLUMN_GAP}{first_desc}",
                width,
                color=color,
            )
        )
        for description_line in description_lines[1:]:
            lines.append(
                format_hud_row(
                    f"{continuation_prefix}{paint(description_line, HUD_TEXT, color)}",
                    width,
                    color=color,
                )
            )

    lines.append(
        format_hud_bottom(width, ("uv add <package>",), "READY", color=color)
    )
    return "\n".join(lines)


def render_package_selector(
    packages: Sequence[Package],
    selected_index: int,
    *,
    terminal_width: int | None = None,
    query: str = "",
    color: bool | None = None,
    ai_query: str | None = None,
    ai_badge: str = "",
    meta_line: str = "",
    reasons: dict[str, str] | None = None,
    search_text: str | None = None,
    search_focused: bool = False,
    loader_text: str = "",
    show_ai_hint: bool = False,
    ai_enabled: bool | None = None,
    rag_enabled: bool | None = None,
) -> str:
    """Render a tactical olive/phosphor-green interactive package picker."""
    use_color = ("NO_COLOR" not in os.environ) if color is None else color
    width = terminal_width or shutil.get_terminal_size(fallback=(96, 24)).columns
    width = max(width, MINIMUM_RENDER_WIDTH)
    if terminal_width is None:
        width = min(width, MAX_RENDER_WIDTH)

    if not packages and ai_query is None and search_text is None and not loader_text:
        return "No matching curated packages found."

    is_ai_mode = ai_query is not None or search_text is not None
    bar_value = search_text if search_text is not None else (ai_query or "")
    title = "UV-AIDE // AI RADAR" if is_ai_mode else "UV-AIDE // PKG RADAR"
    badges = [format_target_count(len(packages))]
    if is_ai_mode and ai_badge:
        badges.insert(0, ai_badge)
    elif query and not is_ai_mode:
        badges.insert(0, f"Q: {query}")
    if rag_enabled is not None:
        badges.insert(0, "RAG:ON" if rag_enabled else "RAG:OFF")
    if ai_enabled is not None:
        badges.insert(0, "AI:ON" if ai_enabled else "AI:OFF")

    position = (
        f"{selected_index + 1:02d}/{len(packages):02d}"
        if packages
        else "00/00"
    )
    if packages:
        selected_index = max(0, min(selected_index, len(packages) - 1))

    lines = [format_hud_top(width, title, badges, color=use_color)]

    inner_width = max(width - 4, 1)
    if is_ai_mode:
        cursor = "█" if search_focused else ""
        label_word = "AI SEARCH"
        prompt_plain = f"◈ {label_word} ▸ "
        max_q = max(inner_width - len(prompt_plain) - len(cursor), 1)
        if len(bar_value) <= max_q:
            shown_q = bar_value
        else:
            shown_q = f"…{bar_value[-(max_q - 1):]}"
        if not bar_value and not search_focused:
            hint_q = "press / to search..."
            shown_q = clamp_text(hint_q, max_q)
            q_color = HUD_TEXT
        else:
            q_color = HUD_AI_QUERY
        if use_color:
            search_bar = (
                f"{paint('◈', HUD_AI_ICON, True)} "
                f"{paint(label_word, HUD_TITLE, True)} "
                f"{paint('▸', HUD_ACCENT, True)} "
                f"{paint(shown_q, q_color, True)}"
                f"{paint(cursor, HUD_TITLE, True)}"
            )
        else:
            search_bar = f"{prompt_plain}{shown_q}{cursor}"
        lines.append(format_hud_row(search_bar, width, color=use_color))
        lines.append(format_hud_divider(width, color=use_color))

    if loader_text:
        lines.append(
            format_hud_row(
                paint(clamp_text(loader_text, inner_width), HUD_TITLE, use_color)
                if not use_color
                else loader_text,
                width,
                color=use_color,
            )
        )
        lines.append(format_hud_divider(width, color=use_color))

    if packages:
        if width < COMPACT_LAYOUT_THRESHOLD:
            lines.extend(
                render_compact_selector(
                    packages,
                    selected_index,
                    width,
                    color=use_color,
                )
            )
        else:
            lines.extend(
                render_selector_table(
                    packages,
                    selected_index,
                    width,
                    color=use_color,
                )
            )
    else:
        empty_msg = (
            "Type what you need and press Enter to run AI search."
            if search_focused
            else "No matching packages — press / to search or refine query."
        )
        lines.append(
            format_hud_row(
                paint(clamp_text(empty_msg, inner_width), HUD_TEXT, use_color),
                width,
                color=use_color,
            )
        )

    if packages:
        active = packages[selected_index]
        reason = reasons.get(active.name, "") if reasons else ""
        pop_text = format_popularity(active)
        url_short = active.project_url.removeprefix("https://")
        cmd_text = f"CMD: uv add {active.name}"
        if pop_text:
            cmd_text = f"{cmd_text}  {pop_text}"
        if reason:
            right_info = clamp_text(reason, max(inner_width - len(cmd_text) - 5, 1))
        elif meta_line:
            right_info = clamp_text(meta_line, max(inner_width - len(cmd_text) - 5, 1))
        else:
            right_info = url_short

        if right_info and len(cmd_text) + 5 + len(right_info) <= inner_width:
            if use_color:
                preview = (
                    f"{paint(cmd_text, HUD_TITLE, True)}"
                    f"{paint('  ·  ', HUD_BORDER, True)}"
                    f"{paint(right_info, HUD_TEXT, True)}"
                )
            else:
                preview = f"{cmd_text}  ·  {right_info}"
        else:
            preview = paint(clamp_text(cmd_text, inner_width), HUD_TITLE, use_color)
    else:
        preview = paint(
            clamp_text(meta_line or "Ready for search.", inner_width),
            HUD_TEXT,
            use_color,
        )

    if search_focused:
        if ai_enabled is not None or rag_enabled is not None:
            footer_hints = ("↵ SEARCH", "^A AI", "^G RAG", "ESC")
        else:
            footer_hints = ("TYPE QUERY", "↵ AI SEARCH", "ESC BROWSE")
    elif show_ai_hint or is_ai_mode:
        if ai_enabled is not None or rag_enabled is not None:
            footer_hints = ("/ SEARCH", "^A AI", "^G RAG", "↵ LOCK")
        else:
            footer_hints = ("/ SEARCH", "↑/↓ NAV", "↵ LOCK")
    else:
        footer_hints = ("↑/↓/TAB NAV", "↵ LOCK", "ESC ABORT")

    lines.append(format_hud_divider(width, color=use_color))
    lines.append(format_hud_row(preview, width, color=use_color))
    lines.append(
        format_hud_bottom(
            width,
            footer_hints,
            position,
            color=use_color,
        )
    )
    return "\n".join(lines)


def render_compact_selector(
    packages: Sequence[Package],
    selected_index: int,
    width: int,
    *,
    color: bool = True,
) -> list[str]:
    """Render selector rows for narrow terminals."""
    inner_width = max(width - 4, 1)
    description_width = max(inner_width - 2, 1)
    lines: list[str] = []

    for index, package in enumerate(packages):
        selected = index == selected_index
        icon = "▸" if selected else "·"
        name_text = clamp_text(f"{icon} {package.name}", inner_width)
        tag_text = clamp_text(
            f"  {format_category_badge(package.category)}",
            inner_width,
        )
        if color and selected:
            row_name = f"{HUD_SELECTED_FG}{name_text}"
            row_tag = paint_category(
                tag_text,
                package.category,
                color=True,
                selected=True,
            )
        elif color:
            clamped_name = clamp_text(package.name, max(inner_width - 2, 1))
            row_name = (
                f"{paint(icon, HUD_BORDER, True)} "
                f"{paint(clamped_name, HUD_NAME, True)}"
            )
            row_tag = paint_category(tag_text, package.category, color=True)
        else:
            row_name = name_text
            row_tag = tag_text

        lines.append(format_hud_row(row_name, width, color=color, selected=selected))
        lines.append(format_hud_row(row_tag, width, color=color, selected=selected))

        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        ) or [""]
        for line in description_lines:
            raw = f"  {line}"
            styled = (
                f"{HUD_SELECTED_TEXT}{raw}"
                if (color and selected)
                else paint(raw, HUD_TEXT, color)
            )
            lines.append(format_hud_row(styled, width, color=color, selected=selected))

    return lines


def render_selector_table(
    packages: Sequence[Package],
    selected_index: int,
    width: int,
    *,
    color: bool = True,
) -> list[str]:
    """Render selector rows inside the tactical HUD table."""
    inner_width = width - 4
    icon_width = 1
    name_width = max(len("PACKAGE"), *(len(package.name) for package in packages))
    category_width = max(
        len("CATEGORY"),
        *(len(format_category_badge(package.category)) for package in packages),
    )
    description_width = (
        inner_width
        - icon_width
        - name_width
        - category_width
        - (3 * len(COLUMN_GAP))
    )
    if description_width < MIN_DESCRIPTION_WIDTH:
        return render_compact_selector(packages, selected_index, width, color=color)

    header = (
        f"{'':<{icon_width}}"
        f"{COLUMN_GAP}"
        f"{'PACKAGE':<{name_width}}"
        f"{COLUMN_GAP}"
        f"{'CATEGORY':<{category_width}}"
        f"{COLUMN_GAP}"
        "DESCRIPTION"
    )
    lines = [
        format_hud_row(paint(header, HUD_ACCENT, color), width, color=color),
        format_hud_divider(width, color=color),
    ]
    continuation_prefix = " " * (
        icon_width + name_width + category_width + (3 * len(COLUMN_GAP))
    )

    for index, package in enumerate(packages):
        selected = index == selected_index
        icon = "▸" if selected else "·"
        tag = format_category_badge(package.category)
        description_lines = textwrap.wrap(
            package.summary,
            width=description_width,
            break_long_words=False,
            break_on_hyphens=False,
        ) or [""]

        if color and selected:
            tag_cell = paint_category(
                f"{tag:<{category_width}}",
                package.category,
                color=True,
                selected=True,
            )
            first_row = (
                f"{HUD_SELECTED_FG}{icon:<{icon_width}}{COLUMN_GAP}"
                f"{package.name:<{name_width}}{COLUMN_GAP}"
                f"{tag_cell}{COLUMN_GAP}"
                f"{HUD_SELECTED_TEXT}{description_lines[0]}"
            )
        elif color:
            tag_cell = paint_category(
                f"{tag:<{category_width}}",
                package.category,
                color=True,
            )
            first_row = (
                f"{paint(f'{icon:<{icon_width}}', HUD_BORDER, True)}{COLUMN_GAP}"
                f"{paint(f'{package.name:<{name_width}}', HUD_NAME, True)}{COLUMN_GAP}"
                f"{tag_cell}{COLUMN_GAP}"
                f"{paint(description_lines[0], HUD_TEXT, True)}"
            )
        else:
            first_row = (
                f"{icon:<{icon_width}}{COLUMN_GAP}"
                f"{package.name:<{name_width}}{COLUMN_GAP}"
                f"{tag:<{category_width}}{COLUMN_GAP}"
                f"{description_lines[0]}"
            )

        lines.append(format_hud_row(first_row, width, color=color, selected=selected))
        for description_line in description_lines[1:]:
            cont_text = f"{continuation_prefix}{description_line}"
            styled = (
                f"{HUD_SELECTED_TEXT}{cont_text}"
                if (color and selected)
                else paint(cont_text, HUD_TEXT, color)
            )
            lines.append(format_hud_row(styled, width, color=color, selected=selected))

    return lines


def _run_inline_ai_search(
    search_query: str,
    *,
    limit: int,
    base_url: str,
    model: str,
    enable_thinking: bool,
    allow_ai: bool,
    use_rag: bool = False,
    draw_fn,
) -> tuple[tuple[Package, ...], str, str, dict[str, str]]:
    """Run AI search in a worker thread while animating the in-HUD loader."""
    loader = TacticalLoader("INITIALIZING AI RADAR", enabled=False)
    holder: dict[str, object] = {}
    done = threading.Event()

    def worker() -> None:
        try:
            holder["result"] = ai_search_packages(
                search_query,
                limit=limit,
                base_url=base_url,
                model=model,
                enable_thinking=enable_thinking,
                allow_ai=allow_ai,
                use_rag=use_rag,
                timeout=120.0 if enable_thinking else 30.0,
                on_progress=loader.update,
            )
        finally:
            done.set()

    thread = threading.Thread(target=worker, daemon=True)
    start_t = time.monotonic()
    frame_idx = 0
    thread.start()
    while not done.wait(0.08):
        elapsed = time.monotonic() - start_t
        draw_fn(loader.format_frame(frame_idx, elapsed))
        frame_idx += 1
    thread.join(timeout=1.0)

    result = holder["result"]
    badge_map = {"ai": "◈ AI LIVE", "rag": "◈ RAG", "hybrid": "◈ HYBRID"}
    badge = badge_map.get(result.mode, "◈ HYBRID")
    elapsed_s = f"{result.elapsed_ms / 1000:.1f}s"
    tools_str = f"TOOLS: {','.join(dict.fromkeys(result.tool_calls))}"
    meta = (
        f"{result.note}  ·  {elapsed_s}"
        if result.note
        else f"{tools_str}  ·  {elapsed_s}"
    )
    return result.packages, badge, meta, result.reasons


def select_package(
    packages: Sequence[Package],
    *,
    query: str = "",
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
    ai_query: str | None = None,
    ai_badge: str = "",
    meta_line: str = "",
    reasons: dict[str, str] | None = None,
    start_in_search: bool = False,
    enable_ai_search: bool = True,
    ai_limit: int = DEFAULT_AI_LIMIT,
    base_url: str = DEFAULT_AI_BASE_URL,
    model: str = DEFAULT_AI_MODEL,
    enable_thinking: bool = False,
    allow_ai: bool = True,
    use_rag: bool = False,
) -> Package | None:
    """Let the developer search and choose a package in the tactical HUD."""
    current_packages = list(packages)
    if not current_packages and not start_in_search:
        return None

    selected_index = 0
    search_text = ai_query if ai_query is not None else query
    search_focused = start_in_search
    current_badge = ai_badge or ("◈ SEARCH" if enable_ai_search else "")
    current_meta = meta_line
    current_reasons = dict(reasons) if reasons else {}
    last_ai_query = (ai_query or "").strip() if ai_query is not None else ""
    ai_on = allow_ai
    rag_on = use_rag
    use_alt_screen = bool(getattr(output_stream, "isatty", lambda: False)())
    is_posix_tty = os.name != "nt" and bool(
        getattr(input_stream, "isatty", lambda: False)()
    )

    def draw(loader_text: str = "") -> None:
        rendered = render_package_selector(
            current_packages,
            selected_index,
            query=query,
            ai_query=search_text if (start_in_search or ai_query is not None) else None,
            ai_badge=current_badge,
            meta_line=current_meta,
            reasons=current_reasons,
            search_text=search_text if (enable_ai_search or search_focused) else None,
            search_focused=search_focused,
            loader_text=loader_text,
            show_ai_hint=enable_ai_search,
            ai_enabled=ai_on if enable_ai_search else None,
            rag_enabled=rag_on if enable_ai_search else None,
        )
        if use_alt_screen:
            output_stream.write("\033[H\033[J")
            output_stream.write(rendered.replace("\n", "\r\n"))
        else:
            output_stream.write(SELECTOR_CLEAR_SCREEN)
            output_stream.write(rendered)
        output_stream.flush()

    def trigger_ai() -> None:
        nonlocal current_packages, selected_index, current_badge
        nonlocal current_meta, current_reasons, last_ai_query, search_focused
        q = search_text.strip()
        if not q:
            return
        pkgs, badge, meta, new_reasons = _run_inline_ai_search(
            q,
            limit=ai_limit,
            base_url=base_url,
            model=model,
            enable_thinking=enable_thinking,
            allow_ai=ai_on,
            use_rag=rag_on,
            draw_fn=draw,
        )
        current_packages = list(pkgs)
        selected_index = 0
        current_badge = badge
        current_meta = meta
        current_reasons = new_reasons
        last_ai_query = q
        search_focused = False

    old_settings = None
    file_descriptor = None
    if is_posix_tty:
        import termios
        import tty

        file_descriptor = input_stream.fileno()
        old_settings = termios.tcgetattr(file_descriptor)
        tty.setcbreak(file_descriptor, termios.TCSANOW)

    try:
        if use_alt_screen:
            output_stream.write(ALT_SCREEN_ENTER)
            output_stream.flush()
        draw()

        while True:
            key = read_key(input_stream, manage_tty=not is_posix_tty)
            if key == "\x03":
                return None

            if key == "up":
                if current_packages:
                    selected_index = (selected_index - 1) % len(current_packages)
                draw()
                continue
            if key == "down":
                if current_packages:
                    selected_index = (selected_index + 1) % len(current_packages)
                draw()
                continue
            if key == "home":
                selected_index = 0
                draw()
                continue
            if key == "end":
                if current_packages:
                    selected_index = len(current_packages) - 1
                draw()
                continue

            if key == "\x01" and enable_ai_search:
                ai_on = not ai_on
                last_ai_query = ""
                mode_state = "AI Radar ON" if ai_on else "AI Radar OFF (fast local)"
                current_meta = f"Switched: {mode_state}"
                draw()
                continue
            if key == "\x07" and enable_ai_search:
                rag_on = not rag_on
                last_ai_query = ""
                rag_state = "RAG ON (bge-small)" if rag_on else "RAG OFF"
                current_meta = f"Switched: {rag_state}"
                draw()
                continue

            if search_focused:
                if key == "escape":
                    search_focused = False
                elif key in {"enter", "\n", "\r"}:
                    if enable_ai_search and search_text.strip() and (
                        search_text.strip() != last_ai_query
                    ):
                        trigger_ai()
                    else:
                        search_focused = False
                elif key in {"\x7f", "\x08"}:
                    search_text = search_text[:-1]
                elif key == "\x15":
                    search_text = ""
                elif len(key) == 1 and key.isprintable():
                    search_text += key
                else:
                    continue
                draw()
                continue

            if key in {"escape", "q"}:
                return None
            if key in {"enter", "\n", "\r"}:
                return current_packages[selected_index] if current_packages else None
            if key == "/" and enable_ai_search:
                search_focused = True
                draw()
                continue
            if key == "k":
                if current_packages:
                    selected_index = (selected_index - 1) % len(current_packages)
            elif key == "j":
                if current_packages:
                    selected_index = (selected_index + 1) % len(current_packages)
            else:
                continue
            draw()
    except KeyboardInterrupt:
        return None
    finally:
        if use_alt_screen:
            output_stream.write(ALT_SCREEN_EXIT)
            output_stream.flush()
        if old_settings is not None and file_descriptor is not None:
            import contextlib
            import termios

            with contextlib.suppress(termios.error, OSError):
                termios.tcsetattr(file_descriptor, termios.TCSANOW, old_settings)


def read_key(input_stream: TextIO, *, manage_tty: bool = True) -> str:
    """Read a single navigation key from a terminal."""
    if os.name == "nt":
        return read_windows_key()

    return read_posix_key(input_stream, manage_tty=manage_tty)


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
        if key == "G":
            return "home"
        if key == "O":
            return "end"
        return key
    if character == "\t":
        return "down"
    if character == "\r":
        return "enter"
    if character == "\x1b":
        return "escape"
    return character


def read_posix_key(input_stream: TextIO, *, manage_tty: bool = True) -> str:
    """Read one POSIX terminal key without buffered escape-sequence loss."""
    import termios
    import tty

    file_descriptor = input_stream.fileno()
    old_settings = None
    if manage_tty:
        old_settings = termios.tcgetattr(file_descriptor)
        tty.setcbreak(file_descriptor, termios.TCSANOW)
    try:
        raw = os.read(file_descriptor, 1)
        if not raw:
            return "escape"
        character = raw.decode("utf-8", errors="ignore")
        if character == "\x1b":
            ready, _, _ = select.select([file_descriptor], [], [], 0.08)
            if not ready:
                return "escape"
            first = os.read(file_descriptor, 1).decode("utf-8", errors="ignore")
            if first in {"[", "O"}:
                sequence = ""
                while len(sequence) < 8:
                    ready, _, _ = select.select([file_descriptor], [], [], 0.05)
                    if not ready:
                        break
                    nxt = os.read(file_descriptor, 1).decode("utf-8", errors="ignore")
                    sequence += nxt
                    if nxt and (nxt.isalpha() or nxt == "~"):
                        break
                if sequence.endswith("A") or sequence == "Z":
                    return "up"
                if sequence.endswith("B"):
                    return "down"
                if sequence.endswith("H") or sequence == "1~":
                    return "home"
                if sequence.endswith("F") or sequence == "4~":
                    return "end"
            return "escape"
        if character in {"\t", "\x0e"}:
            return "down"
        if character == "\x10":
            return "up"
        if character in {"\n", "\r"}:
            return "enter"
        return character
    finally:
        if old_settings is not None:
            termios.tcsetattr(file_descriptor, termios.TCSANOW, old_settings)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the uv-aide CLI."""
    parser = build_parser()
    arguments = parser.parse_args(argv)

    if arguments.command == "suggest":
        packages = suggest_packages(arguments.query, limit=arguments.limit)
        print(render_packages(packages, arguments.format, query=arguments.query))
        return 0

    packages = load_catalog()
    print(render_packages(packages, arguments.format))
    return 0


RADAR_SPINNER_FRAMES = ("◐", "◓", "◑", "◒")
RADAR_SWEEP_FRAMES = (
    "■□□□□□",
    "■■□□□□",
    "□■■□□□",
    "□□■■□□",
    "□□□■■□",
    "□□□□■■",
    "□□□□□■",
    "□□□□■■",
    "□□□■■□",
    "□□■■□□",
    "□■■□□□",
    "■■□□□□",
)


class TacticalLoader:
    """Single-line animated phosphor-green radar loader for long AI operations."""

    def __init__(
        self,
        initial_stage: str,
        *,
        enabled: bool | None = None,
        stream: TextIO | None = None,
        interval: float = 0.08,
    ) -> None:
        self._stream = sys.stdout if stream is None else stream
        self._enabled = (
            bool(getattr(self._stream, "isatty", lambda: False)())
            if enabled is None
            else enabled
        )
        self._color = should_use_color(stream=self._stream)
        self._interval = interval
        self._stage = initial_stage
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_time = 0.0
        self._frame = 0

    def update(self, stage: str) -> None:
        """Update the live stage message shown beside the radar sweep."""
        with self._lock:
            self._stage = stage

    def format_frame(self, frame_index: int, elapsed_s: float) -> str:
        """Format one tactical loader frame clipped safely to terminal width."""
        spin = RADAR_SPINNER_FRAMES[frame_index % len(RADAR_SPINNER_FRAMES)]
        sweep = RADAR_SWEEP_FRAMES[frame_index % len(RADAR_SWEEP_FRAMES)]
        timer = f"{elapsed_s:04.1f}s"
        with self._lock:
            stage = self._stage

        width = shutil.get_terminal_size(fallback=(88, 24)).columns
        # Reserve space for borders, logo, spinner, sweep, and timer
        overhead = 36
        max_stage = max(width - overhead, 10)
        stage_text = clamp_text(stage, max_stage)

        if not self._color:
            return f"[ ◈ AI RADAR ] {spin} [{sweep}] {stage_text} [{timer}]"

        return (
            f"{paint('[ ', HUD_BORDER, True)}"
            f"{paint('◈', HUD_AI_ICON, True)} "
            f"{paint('AI RADAR', HUD_TITLE, True)}"
            f"{paint(' ]', HUD_BORDER, True)} "
            f"{paint(spin, HUD_TITLE, True)} "
            f"{paint('[', HUD_BORDER, True)}"
            f"{paint(sweep, HUD_NAME, True)}"
            f"{paint(']', HUD_BORDER, True)} "
            f"{paint(stage_text, HUD_ACCENT, True)} "
            f"{paint('[ ', HUD_BORDER, True)}"
            f"{paint(timer, HUD_AI_QUERY, True)}"
            f"{paint(' ]', HUD_BORDER, True)}"
        )

    def _run(self) -> None:
        while not self._stop_event.is_set():
            elapsed = time.monotonic() - self._start_time
            line = self.format_frame(self._frame, elapsed)
            self._stream.write(f"\r\033[2K{line}")
            self._stream.flush()
            self._frame += 1
            self._stop_event.wait(self._interval)

    def __enter__(self) -> TacticalLoader:
        if not self._enabled:
            return self
        self._start_time = time.monotonic()
        self._stream.write("\033[?25l")
        self._stream.flush()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        if not self._enabled:
            return
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        self._stream.write("\r\033[2K\033[?25h")
        self._stream.flush()


def render_ai_status(
    report: EligibilityReport,
    *,
    model: str = DEFAULT_AI_MODEL,
    base_url: str = DEFAULT_AI_BASE_URL,
    terminal_width: int | None = None,
    color: bool | None = None,
) -> str:
    """Render hardware eligibility and local AI server status in the HUD."""
    use_color = should_use_color(color)
    width = terminal_width or shutil.get_terminal_size(fallback=(84, 24)).columns
    width = max(min(width, MAX_RENDER_WIDTH), 64)
    specs = report.specs

    gate_label = "ELIGIBLE" if report.eligible_for_local_model else "BLOCKED"
    rows = [
        ("PLATFORM", f"{specs.os_name} / {specs.arch}"),
        ("RAM", f"{specs.ram_gb:.1f} GB (gate: >= 16 GB)"),
        ("FREE DISK", f"{specs.free_disk_gb:.1f} GB (gate: >= 10 GB)"),
        ("MLX SERVER", specs.mlx_server_path or "not installed"),
        ("ENDPOINT", f"{base_url} ({'ONLINE' if specs.server_online else 'OFFLINE'})"),
        ("MODEL", model),
    ]
    lines = [
        format_hud_top(
            width,
            "UV-AIDE // AI SYSTEM CHECK",
            [gate_label],
            color=use_color,
        )
    ]
    for label, value in rows:
        key_text = paint(f"{label:<12}", HUD_ACCENT, use_color)
        val_color = HUD_TITLE if value.endswith("ONLINE)") else HUD_TEXT
        if label == "MLX SERVER" and specs.mlx_server_path is None:
            val_color = HUD_WARN
        val_text = paint(clamp_text(value, max(width - 18, 12)), val_color, use_color)
        lines.append(format_hud_row(f"{key_text}  {val_text}", width, color=use_color))

    if report.reasons:
        lines.append(format_hud_divider(width, color=use_color))
        for reason in report.reasons:
            lines.append(
                format_hud_row(
                    paint(clamp_text(reason, width - 4), HUD_WARN, use_color),
                    width,
                    color=use_color,
                )
            )

    lines.append(format_hud_divider(width, color=use_color))
    lines.append(
        format_hud_row(
            paint(
                clamp_text(report.recommended_action, width - 4),
                HUD_TITLE if report.eligible_for_local_model else HUD_ACCENT,
                use_color,
            ),
            width,
            color=use_color,
        )
    )
    lines.append(
        format_hud_bottom(width, ("uvpy ai search",), gate_label, color=use_color)
    )
    return "\n".join(lines)


def handle_ai_command(arguments: argparse.Namespace) -> int:
    """Dispatch uvpy ai subcommands."""
    if arguments.ai_command == "status":
        specs = detect_system_specs(base_url=arguments.base_url)
        report = evaluate_eligibility(specs, model=arguments.model)
        print(
            render_ai_status(
                report,
                model=arguments.model,
                base_url=arguments.base_url,
            )
        )
        return 0 if (report.eligible_for_local_model or specs.server_online) else 1

    if arguments.ai_command == "stop":
        pid_file = server_pid_path()
        if not pid_file.exists():
            print("No managed mlx_lm.server PID file found.")
            return 0
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGTERM)
            print(f"Stopped managed mlx_lm.server (PID {pid}).")
        except (ValueError, ProcessLookupError):
            print("Managed mlx_lm.server process was already stopped.")
        except PermissionError:
            print("Permission denied while stopping managed mlx_lm.server.")
            return 1
        finally:
            pid_file.unlink(missing_ok=True)
        return 0

    if arguments.ai_command == "start":
        base_url = f"http://127.0.0.1:{arguments.port}"
        specs = detect_system_specs(base_url=base_url)
        report = evaluate_eligibility(specs, model=arguments.model)
        print(render_ai_status(report, model=arguments.model, base_url=base_url))

        if specs.server_online:
            return 0
        if not report.eligible_for_local_model:
            return 1

        mlx_bin = specs.mlx_server_path
        if mlx_bin is None:
            if not arguments.yes:
                if not sys.stdin.isatty():
                    print("Refusing to install mlx-lm without --yes.")
                    return 1
                answer = input("Install mlx-lm via uv tool install mlx-lm? [y/N] ")
                if answer.strip().lower() not in {"y", "yes"}:
                    print("Cancelled.")
                    return 1
            install = subprocess.run(["uv", "tool", "install", "mlx-lm"], check=False)
            if install.returncode != 0:
                return install.returncode
            mlx_bin = shutil.which("mlx_lm.server")
            if mlx_bin is None:
                print("mlx_lm.server not found on PATH after installation.")
                return 1

        log_file = server_log_path()
        pid_file = server_pid_path()
        log_file.parent.mkdir(parents=True, exist_ok=True)
        thinking_flag = "false" if arguments.no_thinking else "true"
        command = [
            mlx_bin,
            "--model",
            arguments.model,
            "--port",
            str(arguments.port),
            "--chat-template-args",
            json.dumps({"enable_thinking": thinking_flag == "true"}),
        ]
        with log_file.open("ab") as log_handle:
            process = subprocess.Popen(
                command,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        pid_file.write_text(str(process.pid), encoding="utf-8")
        print(f"Launched mlx_lm.server (PID {process.pid}). Log: {log_file}")
        if arguments.no_wait:
            return 0

        short_model = arguments.model.split("/")[-1]
        with TacticalLoader(f"LOADING {short_model} :{arguments.port}") as loader:
            for _ in range(60):
                if process.poll() is not None:
                    loader.update("SERVER EXITED EARLY")
                    break
                if check_server_online(base_url, timeout=0.5):
                    badge = paint("◈ AI ONLINE", HUD_TITLE, should_use_color())
                    print(f"\r\033[2K{badge} at {base_url}")
                    return 0
                time.sleep(0.8)
        if process.poll() is not None:
            print(f"Server exited early. Check log: {log_file}")
            return 1
        print(f"Still loading model in background. Check log: {log_file}")
        return 0

    # ai search
    query_text = " ".join(arguments.query).strip()
    is_tty = sys.stdin.isatty() and sys.stdout.isatty()

    if not query_text and is_tty and not arguments.json and not arguments.list:
        initial_pkgs = suggest_packages("", limit=arguments.limit)
        selected_package = select_package(
            initial_pkgs,
            ai_query="",
            ai_badge="◈ AI READY",
            meta_line="Type what you need and press Enter for AI search",
            start_in_search=True,
            enable_ai_search=True,
            ai_limit=arguments.limit,
            base_url=arguments.base_url,
            model=arguments.model,
            enable_thinking=arguments.think,
            allow_ai=not arguments.no_ai,
            use_rag=arguments.rag,
        )
        if selected_package is None:
            print(paint("\n[ABORTED]", HUD_ACCENT, should_use_color()))
            return 130
        tag = paint("[LOCKED]", HUD_TITLE, should_use_color())
        print(f"\n{tag} uv add {selected_package.name}")
        return 0

    if not query_text:
        print("Provide a search query: uvpy ai search '<intent>'")
        return 1

    use_loader = not arguments.json and sys.stdout.isatty()
    with TacticalLoader("INITIALIZING AI RADAR", enabled=use_loader) as loader:
        result = ai_search_packages(
            query_text,
            limit=arguments.limit,
            base_url=arguments.base_url,
            model=arguments.model,
            enable_thinking=arguments.think,
            allow_ai=not arguments.no_ai,
            use_rag=arguments.rag,
            timeout=120.0 if arguments.think else 30.0,
            on_progress=loader.update if use_loader else None,
        )
    if arguments.json:
        print(
            json.dumps(
                {
                    "query": result.query,
                    "mode": result.mode,
                    "elapsed_ms": result.elapsed_ms,
                    "tool_calls": list(result.tool_calls),
                    "note": result.note,
                    "packages": [
                        {
                            **pkg.as_dict(),
                            "reason": result.reasons.get(pkg.name, ""),
                        }
                        for pkg in result.packages
                    ],
                },
                indent=2,
            )
        )
        return 0

    if not result.packages:
        print("No matching curated packages found.")
        return 0

    badge_map = {"ai": "◈ AI LIVE", "rag": "◈ RAG", "hybrid": "◈ HYBRID"}
    ai_badge = badge_map.get(result.mode, "◈ HYBRID")
    elapsed = f"{result.elapsed_ms / 1000:.1f}s"
    tools_str = f"TOOLS: {','.join(dict.fromkeys(result.tool_calls))}"
    meta_line = f"{tools_str}  ·  {elapsed}"
    if result.note:
        meta_line = f"{result.note}  ·  {elapsed}"

    if arguments.list or not sys.stdin.isatty() or not sys.stdout.isatty():
        print(
            render_package_selector(
                result.packages,
                selected_index=0,
                query=result.query,
                ai_query=result.query,
                ai_badge=ai_badge,
                meta_line=meta_line,
                reasons=result.reasons,
                color=should_use_color(),
            )
        )
        return 0

    selected_package = select_package(
        result.packages,
        query=result.query,
        ai_query=result.query,
        ai_badge=ai_badge,
        meta_line=meta_line,
        reasons=result.reasons,
        enable_ai_search=True,
        ai_limit=arguments.limit,
        base_url=arguments.base_url,
        model=arguments.model,
        enable_thinking=arguments.think,
        allow_ai=not arguments.no_ai,
        use_rag=arguments.rag,
    )
    if selected_package is None:
        print(paint("\n[ABORTED]", HUD_ACCENT, should_use_color()))
        return 130
    tag = paint("[LOCKED]", HUD_TITLE, should_use_color())
    print(f"\n{tag} uv add {selected_package.name}")
    return 0


def uvpy_main(argv: Sequence[str] | None = None) -> int:
    """Run the uvpy CLI."""
    parser = build_uvpy_parser()
    arguments = parser.parse_args(argv)

    if arguments.command == "ai":
        return handle_ai_command(arguments)

    if arguments.command == "rag":
        arguments.ai_command = "search"
        arguments.rag = True
        return handle_ai_command(arguments)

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
    if arguments.pick:
        if not packages:
            return 1
        try:
            with (
                open("/dev/tty", "rb", buffering=0) as tty_in,
                open("/dev/tty", "w", encoding="utf-8") as tty_out,
            ):
                selected_package = select_package(
                    packages,
                    query=arguments.query,
                    input_stream=tty_in,  # type: ignore[arg-type]
                    output_stream=tty_out,
                )
        except OSError:
            return 1
        if selected_package is None:
            return 130
        print(selected_package.name)
        return 0

    output_format = "table" if arguments.list else arguments.format

    if output_format != "selector":
        print(render_packages(packages, output_format, query=arguments.query))
        return 0

    if not packages:
        print(render_packages(packages, "table", query=arguments.query))
        return 0

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(render_packages(packages, "table", query=arguments.query))
        return 0

    selected_package = select_package(packages, query=arguments.query)
    if selected_package is None:
        print(paint("\n[ABORTED]", HUD_ACCENT, should_use_color()))
        return 130

    tag = paint("[LOCKED]", HUD_TITLE, should_use_color())
    print(f"\n{tag} uv add {selected_package.name}")
    return 0
