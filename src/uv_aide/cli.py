"""Command-line interface for uv-aide."""

from __future__ import annotations

import argparse
import json
import os
import re
import select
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
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# Tactical Phosphor (military green HUD) 256-color palette
HUD_RESET = "\033[0m"
HUD_BORDER = "\033[38;5;65m"
HUD_TITLE = "\033[1;38;5;120m"
HUD_ACCENT = "\033[38;5;143m"
HUD_NAME = "\033[1;38;5;114m"
HUD_TEXT = "\033[38;5;108m"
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
            badge_parts.append(paint("[ ", HUD_BORDER, True))
            badge_parts.append(paint(badge, HUD_ACCENT, True))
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
) -> str:
    """Render a tactical olive/phosphor-green interactive package picker."""
    if not packages:
        return "No matching curated packages found."

    use_color = ("NO_COLOR" not in os.environ) if color is None else color
    width = terminal_width or shutil.get_terminal_size(fallback=(96, 24)).columns
    width = max(width, MINIMUM_RENDER_WIDTH)
    if terminal_width is None:
        width = min(width, MAX_RENDER_WIDTH)
    selected_index = max(0, min(selected_index, len(packages) - 1))

    badges = [format_target_count(len(packages))]
    if query:
        badges.insert(0, f"Q: {query}")

    position = f"{selected_index + 1:02d}/{len(packages):02d}"
    lines = [format_hud_top(width, "UV-AIDE // PKG RADAR", badges, color=use_color)]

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

    active = packages[selected_index]
    inner_width = max(width - 4, 1)
    url_short = active.project_url.removeprefix("https://")
    cmd_text = f"CMD: uv add {active.name}"
    if len(cmd_text) + 5 + len(url_short) <= inner_width:
        if use_color:
            preview = (
                f"{paint(cmd_text, HUD_TITLE, True)}"
                f"{paint('  ·  ', HUD_BORDER, True)}"
                f"{paint(url_short, HUD_TEXT, True)}"
            )
        else:
            preview = f"{cmd_text}  ·  {url_short}"
    else:
        preview = paint(clamp_text(cmd_text, inner_width), HUD_TITLE, use_color)

    lines.append(format_hud_divider(width, color=use_color))
    lines.append(format_hud_row(preview, width, color=use_color))
    lines.append(
        format_hud_bottom(
            width,
            ("↑/↓/TAB NAV", "↵ LOCK", "ESC ABORT"),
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


def select_package(
    packages: Sequence[Package],
    *,
    query: str = "",
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
) -> Package | None:
    """Let the developer choose a package in the tactical terminal HUD."""
    if not packages:
        return None

    selected_index = 0
    use_alt_screen = bool(getattr(output_stream, "isatty", lambda: False)())
    is_posix_tty = os.name != "nt" and bool(
        getattr(input_stream, "isatty", lambda: False)()
    )

    def draw() -> None:
        rendered = render_package_selector(packages, selected_index, query=query)
        if use_alt_screen:
            output_stream.write("\033[H\033[J")
            output_stream.write(rendered.replace("\n", "\r\n"))
        else:
            output_stream.write(SELECTOR_CLEAR_SCREEN)
            output_stream.write(rendered)
        output_stream.flush()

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
            if key in {"enter", "\n", "\r"}:
                return packages[selected_index]
            if key in {"escape", "\x03", "q"}:
                return None
            if key in {"up", "k"}:
                selected_index = (selected_index - 1) % len(packages)
            elif key in {"down", "j"}:
                selected_index = (selected_index + 1) % len(packages)
            elif key == "home":
                selected_index = 0
            elif key == "end":
                selected_index = len(packages) - 1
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
            import termios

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
