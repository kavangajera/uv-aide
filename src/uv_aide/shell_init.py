"""Install shell completion for uv-aide."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

COMPLETION_MARKER_START = "# uv-aide completion start"
COMPLETION_MARKER_END = "# uv-aide completion end"
SUPPORTED_SHELLS = ("powershell", "pwsh", "bash", "zsh", "fish")


@dataclass(frozen=True, slots=True)
class InitResult:
    """Result of installing shell completion."""

    shell: str
    profile_path: Path
    changed: bool
    message: str


def detect_shell(
    *,
    env: dict[str, str] | None = None,
    platform: str | None = None,
) -> str:
    """Detect the most likely interactive shell."""
    environment = os.environ if env is None else env
    platform_name = platform or sys.platform

    shell = Path(environment.get("SHELL", "")).name.lower()
    if shell in {"bash", "zsh", "fish"}:
        return shell

    configured_shell = normalize_shell_name(environment.get("UVPY_SHELL", ""))
    if configured_shell:
        return configured_shell

    process_shell = detect_parent_shell(platform_name)
    if process_shell:
        return process_shell

    if platform_name.startswith("win"):
        return "powershell"

    return "bash"


def normalize_shell_name(value: str) -> str | None:
    """Normalize process names to supported shell names."""
    name = Path(value).name.lower()
    if name.endswith(".exe"):
        name = name[:-4]

    if name in {"powershell", "pwsh", "bash", "zsh", "fish"}:
        return name

    return None


def detect_parent_shell(platform_name: str) -> str | None:
    """Detect the parent shell process without third-party dependencies."""
    parent_process_id = os.getppid()

    if platform_name.startswith("win"):
        return detect_windows_parent_shell(parent_process_id)

    return detect_posix_parent_shell(parent_process_id)


def detect_windows_parent_shell(parent_process_id: int) -> str | None:
    """Detect the parent shell on Windows."""
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-Process -Id {parent_process_id}).ProcessName",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if result.returncode != 0:
        return None

    return normalize_shell_name(result.stdout.strip())


def detect_posix_parent_shell(parent_process_id: int) -> str | None:
    """Detect the parent shell on POSIX systems."""
    try:
        result = subprocess.run(
            ["ps", "-p", str(parent_process_id), "-o", "comm="],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if result.returncode != 0:
        return None

    return normalize_shell_name(result.stdout.strip())


def default_profile_path(shell: str, *, home: Path | None = None) -> Path:
    """Return the profile file that should receive completion setup."""
    home_path = home or Path.home()

    if shell == "powershell":
        return home_path / "Documents" / "WindowsPowerShell" / "profile.ps1"
    if shell == "pwsh":
        return home_path / "Documents" / "PowerShell" / "profile.ps1"
    if shell == "bash":
        return home_path / ".bashrc"
    if shell == "zsh":
        return home_path / ".zshrc"
    if shell == "fish":
        return home_path / ".config" / "fish" / "config.fish"

    supported = ", ".join(SUPPORTED_SHELLS)
    raise ValueError(f"Unsupported shell '{shell}'. Supported shells: {supported}")


def quote_posix_shell_string(value: str) -> str:
    """Quote a value for POSIX shell single-quoted strings."""
    return "'" + value.replace("'", "'\"'\"'") + "'"


def render_shell_completion(
    shell: str,
    *,
    command_path: str = "uvpy",
    tab_ui: bool = False,
) -> str:
    """Render the shell-specific completion setup."""
    if shell in {"powershell", "pwsh"}:
        command = quote_powershell_string(command_path)
        script = f"& {command} completion powershell | Invoke-Expression"
        if tab_ui:
            script = f"{script}\n\n{render_powershell_tab_ui(command)}"
        return script

    if shell == "bash":
        command = quote_posix_shell_string(command_path)
        return """
_uvpy_uv_completion() {
    local command="${COMP_WORDS[0]}"
    local subcommand="${COMP_WORDS[1]}"
    local current="${COMP_WORDS[COMP_CWORD]}"

    if [[ "$command" != "uv" && "$command" != "uvpy" ]]; then
        return
    fi
    if [[ "$subcommand" != "add" ]]; then
        return
    fi

    mapfile -t COMPREPLY < <(__UVPY_COMMAND__ _complete add "$current" --format names)
}

complete -F _uvpy_uv_completion uv
complete -F _uvpy_uv_completion uvpy
""".strip().replace("__UVPY_COMMAND__", command)

    if shell == "zsh":
        command = quote_posix_shell_string(command_path)
        header_fmt = (
            "$'\\n%F{65}┌─[%f %B%F{120}UV-AIDE // PKG RADAR%f%b "
            "%F{65}]─[%f %F{143}TAB/ARROWS%f %F{65}]─[%f "
            "%F{120}ENTER LOCK%f %F{65}]%f'"
        )
        list_prompt = (
            "'%F{65}└─[%f %F{143}%p%f %F{65}]─[%f "
            "%F{120}TAB%f %F{108}cycles%f %F{65}]%f'"
        )
        select_prompt = (
            "'%F{65}└─[%f %B%F{120}▸ LOCK%f%b %F{65}·%f "
            "%F{143}%p%f %F{65}]%f'"
        )
        color_rule = (
            "'=(#b)(#s)([[:alnum:]_.-]##)[[:space:]]##│[[:space:]]##"
            "([^:]##):(*)=38;5;108=38;5;114;1=38;5;143=38;5;108'"
        )
        script = f"""
zmodload -i zsh/complist
autoload -Uz compinit
if ! whence -w compdef >/dev/null 2>&1; then
    compinit
fi

zstyle ':completion:*:*:(uv|uvpy):*:uvpy-packages' menu select=1
zstyle ':completion:*:*:(uv|uvpy):*:uvpy-packages' group-name ''
zstyle ':completion:*:*:(uv|uvpy):*:uvpy-packages' list-separator '│'
zstyle ':completion:*:*:(uv|uvpy):*:uvpy-packages' format {header_fmt}
zstyle ':completion:*:*:(uv|uvpy):*:uvpy-packages' list-prompt {list_prompt}
zstyle ':completion:*:*:(uv|uvpy):*:uvpy-packages' select-prompt {select_prompt}
zstyle ':completion:*:*:(uv|uvpy):*:uvpy-packages' list-colors \\
    {color_rule} \\
    'ma=48;5;22;38;5;120;1'

_uvpy_uv_completion() {{
    if [[ "$words[2]" != "add" ]]; then
        return 1
    fi

    local -a packages
    packages=("${{(@f)$({command} _complete add "$PREFIX" --format zsh)}}")
    if (( ${{#packages}} == 0 )); then
        return 1
    fi

    _describe -t uvpy-packages 'packages' packages -V uvpy-packages
}}

compdef _uvpy_uv_completion uv
compdef _uvpy_uv_completion uvpy
""".strip()
        if tab_ui:
            script = f"{script}\n\n{render_zsh_tab_ui(command)}"
        return script

    if shell == "fish":
        command = quote_posix_shell_string(command_path)
        return """
function __uvpy_complete_add
    set -l tokens (commandline -opc)
    if test (count $tokens) -lt 2
        return
    end
    if test $tokens[2] != add
        return
    end

    __UVPY_COMMAND__ _complete add (commandline -ct) --format fish
end

complete -c uv -f -a "(__uvpy_complete_add)"
complete -c uvpy -f -a "(__uvpy_complete_add)"
""".strip().replace("__UVPY_COMMAND__", command)

    supported = ", ".join(SUPPORTED_SHELLS)
    raise ValueError(f"Unsupported shell '{shell}'. Supported shells: {supported}")


def quote_powershell_string(value: str) -> str:
    """Quote a value for PowerShell single-quoted strings."""
    return "'" + value.replace("'", "''") + "'"


def render_zsh_tab_ui(command: str) -> str:
    """Render an opt-in ZLE Tab UI widget launching the tactical HUD picker."""
    pattern = (
        r"(^|[[:space:]])(uv|uvpy)[[:space:]]+add[[:space:]]+([^[:space:]]*)$"
    )
    return f"""
_uvpy_tab_ui() {{
    local pattern='{pattern}'
    if [[ "$LBUFFER" =~ $pattern ]]; then
        local query="${{match[3]}}"
        local selected
        selected="$({command} add "$query" --pick --limit 10)"
        local exit_code=$?
        if (( exit_code == 0 )) && [[ -n "$selected" ]]; then
            local prefix="${{LBUFFER%$query}}"
            LBUFFER="${{prefix}}${{selected}}"
        elif (( exit_code == 1 )); then
            zle expand-or-complete
            return
        fi
        zle reset-prompt
        return
    fi

    zle expand-or-complete
}}

zle -N _uvpy_tab_ui
bindkey '^I' _uvpy_tab_ui
""".strip()


def render_powershell_tab_ui(command: str) -> str:
    """Render an opt-in tactical green PSReadLine Tab UI for uv add."""
    return f"""
function Invoke-UvpyTabUi {{
    $line = ''
    $cursor = 0
    [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState(
        [ref]$line,
        [ref]$cursor
    )
    $prefix = $line.Substring(0, $cursor)

    if ($prefix -notmatch '(^|\\s)(uv|uvpy)\\s+add\\s+(?<word>[^\\s]*)$') {{
        [Microsoft.PowerShell.PSConsoleReadLine]::TabCompleteNext()
        return
    }}

    $word = $Matches['word']
    $wordStart = $cursor - $word.Length
    $lineBeforeWord = $prefix.Substring(0, $wordStart)

    if (-not $global:UvpyTabUiState) {{
        $global:UvpyTabUiState = @{{
            Query = ''
            Replacement = ''
            LineBeforeWord = ''
            WordStart = -1
            Index = 0
        }}
    }}

    if (
        $global:UvpyTabUiState.WordStart -eq $wordStart -and
        $global:UvpyTabUiState.LineBeforeWord -eq $lineBeforeWord -and
        $global:UvpyTabUiState.Replacement -eq $word
    ) {{
        $query = $global:UvpyTabUiState.Query
    }} else {{
        $query = $word
        $global:UvpyTabUiState.Query = $query
        $global:UvpyTabUiState.LineBeforeWord = $lineBeforeWord
        $global:UvpyTabUiState.WordStart = $wordStart
        $global:UvpyTabUiState.Index = 0
    }}

    $items = @(& {command} _complete add $query `
        --page 0 --page-size 10 --format powershell)
    if ($items.Count -eq 0) {{
        [Microsoft.PowerShell.PSConsoleReadLine]::TabCompleteNext()
        return
    }}

    $selectedIndex = $global:UvpyTabUiState.Index % $items.Count
    $selectedColumns = $items[$selectedIndex] -split "`t", 3
    if ($selectedColumns.Count -lt 3) {{
        [Microsoft.PowerShell.PSConsoleReadLine]::TabCompleteNext()
        return
    }}

    $selectedName = $selectedColumns[0]
    [Microsoft.PowerShell.PSConsoleReadLine]::Replace(
        $wordStart,
        $word.Length,
        $selectedName
    )
    [Microsoft.PowerShell.PSConsoleReadLine]::SetCursorPosition(
        $wordStart + $selectedName.Length
    )

    $global:UvpyTabUiState.Replacement = $selectedName
    $global:UvpyTabUiState.Index += 1

    $esc = [char]27
    $rst = "$esc[0m"
    $brd = "$esc[38;5;65m"
    $ttl = "$esc[1;38;5;120m"
    $acc = "$esc[38;5;143m"
    $nam = "$esc[1;38;5;114m"
    $txt = "$esc[38;5;108m"
    $selBg = "$esc[48;5;22m"
    $selFg = "$esc[48;5;22;1;38;5;120m"
    $selTxt = "$esc[22;48;5;22;38;5;150m"
    $catMap = @{{
        'ai' = @('◆', 120); 'ml' = @('◈', 48); 'nlp' = @('✦', 156)
        'vector' = @('△', 44); 'data' = @('▤', 74); 'database' = @('≡', 39)
        'search' = @('⌖', 221); 'web' = @('◎', 81); 'networking' = @('⇄', 73)
        'cloud' = @('▲', 117); 'security' = @('❖', 203)
        'observability' = @('◐', 214); 'evaluation' = @('✓', 179)
        'testing' = @('✧', 220); 'quality' = @('★', 149); 'cli' = @('❯', 154)
        'workflow' = @('↻', 176); 'integration' = @('⊞', 141)
        'configuration' = @('▪', 143); 'docs' = @('☰', 186)
        'visualization' = @('◢', 210); 'scientific' = @('∆', 115)
        'geospatial' = @('⊕', 78); 'apps' = @('▣', 110)
        'packaging' = @('▫', 180); 'media' = @('▷', 204)
        'finance' = @('¤', 222); 'blockchain' = @('◇', 135)
        'scraping' = @('↓', 209); 'utility' = @('∙', 109)
        'general' = @('○', 108)
    }}
    $useVt = [bool]$Host.UI.SupportsVirtualTerminal

    $winWidth = 88
    try {{
        $rawW = $Host.UI.RawUI.WindowSize.Width - 1
        $winWidth = [Math]::Max(72, [Math]::Min($rawW, 108))
    }} catch {{}}
    $inner = $winWidth - 4
    $descWidth = [Math]::Max(16, $inner - 40)
    $countLabel = '{{0:D2}} TARGETS' -f $items.Count
    $posLabel = '{{0:D2}}/{{1:D2}}' -f ($selectedIndex + 1), $items.Count
    $queryLabel = if ($query) {{ "[ Q: $query ]─" }} else {{ '' }}
    $topLeft = "┌─[ UV-AIDE // PKG RADAR ]"
    $topRight = "$queryLabel[ $countLabel ]─┐"
    $topGap = [Math]::Max(0, $winWidth - $topLeft.Length - $topRight.Length)
    $topFill = '─' * $topGap
    $divider = '├' + ('─' * ($winWidth - 2)) + '┤'
    $botLeft = "└─[ TAB CYCLE ]"
    $botRight = "[ $posLabel ]─┘"
    $botGap = [Math]::Max(0, $winWidth - $botLeft.Length - $botRight.Length)
    $botFill = '─' * $botGap
    $headerText = '  PACKAGE             CATEGORY       DESCRIPTION'

    Write-Host ''
    if ($useVt) {{
        Write-Host "$brd$topLeft$topFill$ttl$topRight$rst"
        $hdrPad = ' ' * [Math]::Max(0, $inner - $headerText.Length)
        Write-Host "$brd│$rst $acc$headerText$hdrPad$rst $brd│$rst"
        Write-Host "$brd$divider$rst"
    }} else {{
        Write-Host "$topLeft$topFill$topRight" -ForegroundColor DarkGreen
        Write-Host $headerText -ForegroundColor DarkYellow
    }}

    for ($index = 0; $index -lt $items.Count; $index += 1) {{
        $columns = $items[$index] -split "`t", 3
        if ($columns.Count -lt 3) {{
            continue
        }}
        $icon = if ($index -eq $selectedIndex) {{ '>' }} else {{ ' ' }}
        $pkg = $columns[0]
        if ($pkg.Length -gt 18) {{ $pkg = $pkg.Substring(0, 17) + '…' }}
        $catKey = $columns[1].ToLower()
        $catInfo = if ($catMap.ContainsKey($catKey)) {{
            $catMap[$catKey]
        }} else {{
            @('○', 108)
        }}
        $catIcon = $catInfo[0]
        $catColor = $catInfo[1]
        $cat = "[{{0}} {{1}}]" -f $catIcon, $columns[1]
        if ($cat.Length -gt 16) {{ $cat = $cat.Substring(0, 15) + '…' }}
        $summary = $columns[2]
        if ($summary.Length -gt $descWidth) {{
            $summary = $summary.Substring(0, $descWidth - 1) + '…'
        }}
        $plainRow = ' {{0}} {{1,-18}} {{2,-16}} {{3}}' -f $icon, $pkg, $cat, $summary
        $rowPad = ' ' * [Math]::Max(0, $inner - $plainRow.Length)

        if ($useVt) {{
            if ($index -eq $selectedIndex) {{
                $selLeft = ' {{0}} {{1,-18}} ' -f $icon, $pkg
                $selCat = '{{0,-16}} ' -f $cat
                $selTag = "$esc[22;48;5;22;38;5;${{catColor}}m"
                Write-Host (
                    "$brd│$rst$selBg $selFg$selLeft" +
                    "$selTag$selCat$selTxt$summary$rowPad $rst$brd│$rst"
                )
            }} else {{
                $leftPart = ' {{0}} ' -f $icon
                $pkgPart = '{{0,-18}} ' -f $pkg
                $catPart = '{{0,-16}} ' -f $cat
                $catFg = "$esc[38;5;${{catColor}}m"
                Write-Host (
                    "$brd│$rst $brd$leftPart$rst$nam$pkgPart$rst" +
                    "$catFg$catPart$rst$txt$summary$rowPad$rst $brd│$rst"
                )
            }}
        }} elseif ($index -eq $selectedIndex) {{
            Write-Host $plainRow -ForegroundColor Green -BackgroundColor DarkGreen
        }} else {{
            Write-Host $plainRow -ForegroundColor DarkGreen
        }}
    }}

    if ($useVt) {{
        Write-Host "$brd$botLeft$botFill$ttl$botRight$rst"
    }} else {{
        Write-Host "$botLeft$botFill$botRight" -ForegroundColor DarkGreen
    }}
}}

Set-PSReadLineKeyHandler -Key Tab -ScriptBlock {{ Invoke-UvpyTabUi }}
""".strip()


def render_profile_block(
    shell: str,
    *,
    command_path: str = "uvpy",
    tab_ui: bool = False,
) -> str:
    """Render the managed profile block."""
    script = render_shell_completion(
        shell,
        command_path=command_path,
        tab_ui=tab_ui,
    )
    return f"{COMPLETION_MARKER_START}\n{script}\n{COMPLETION_MARKER_END}\n"


def install_completion(
    *,
    shell: str,
    profile_path: Path | None = None,
    home: Path | None = None,
    yes: bool = False,
    dry_run: bool = False,
    command_path: str = "uvpy",
    tab_ui: bool = False,
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
) -> InitResult:
    """Install shell completion into the detected profile."""
    profile = profile_path or default_profile_path(shell, home=home)
    block = render_profile_block(
        shell,
        command_path=command_path,
        tab_ui=tab_ui,
    )

    if not yes and not dry_run:
        if not input_stream.isatty():
            message = "Refusing to edit a shell profile without --yes."
            return InitResult(shell, profile, changed=False, message=message)

        output_stream.write(f"Add uv-aide completion to {profile}? [y/N] ")
        output_stream.flush()
        answer = input_stream.readline().strip().lower()
        if answer not in {"y", "yes"}:
            return InitResult(shell, profile, changed=False, message="Cancelled.")

    existing_content = ""
    if profile.exists():
        existing_content = profile.read_text(encoding="utf-8")

    new_content = upsert_profile_block(existing_content, block)
    changed = new_content != existing_content

    if dry_run:
        message = "Would update shell profile." if changed else "Already configured."
        return InitResult(shell, profile, changed=changed, message=message)

    if changed:
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text(new_content, encoding="utf-8")
        return InitResult(
            shell,
            profile,
            changed=True,
            message="Shell profile updated.",
        )

    return InitResult(shell, profile, changed=False, message="Already configured.")


def upsert_profile_block(content: str, block: str) -> str:
    """Insert or replace the managed completion block in a profile."""
    start_index = content.find(COMPLETION_MARKER_START)
    end_index = content.find(COMPLETION_MARKER_END)

    if start_index != -1 and end_index != -1 and start_index < end_index:
        end_index += len(COMPLETION_MARKER_END)
        replacement = block.rstrip()
        return f"{content[:start_index]}{replacement}{content[end_index:]}"

    separator = "" if not content or content.endswith("\n") else "\n"
    return f"{content}{separator}\n{block}" if content else block
