"""Install shell completion for uv-aide."""

from __future__ import annotations

import os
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

    parent_process = environment.get("UVPY_SHELL", "").lower()
    if parent_process in SUPPORTED_SHELLS:
        return parent_process

    if platform_name.startswith("win"):
        return "powershell"

    return "bash"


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


def render_shell_completion(shell: str, *, command_path: str = "uvpy") -> str:
    """Render the shell-specific completion setup."""
    if shell in {"powershell", "pwsh"}:
        command = quote_powershell_string(command_path)
        return f"& {command} completion powershell | Invoke-Expression"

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
        return """
_uvpy_uv_completion() {
    if [[ "$words[2]" != "add" ]]; then
        return
    fi

    local -a packages
    packages=("${(@f)$(__UVPY_COMMAND__ _complete add "$PREFIX" --format names)}")
    compadd -a packages
}

compdef _uvpy_uv_completion uv
compdef _uvpy_uv_completion uvpy
""".strip().replace("__UVPY_COMMAND__", command)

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

    __UVPY_COMMAND__ _complete add (commandline -ct) --format names
end

complete -c uv -f -a "(__uvpy_complete_add)"
complete -c uvpy -f -a "(__uvpy_complete_add)"
""".strip().replace("__UVPY_COMMAND__", command)

    supported = ", ".join(SUPPORTED_SHELLS)
    raise ValueError(f"Unsupported shell '{shell}'. Supported shells: {supported}")


def quote_powershell_string(value: str) -> str:
    """Quote a value for PowerShell single-quoted strings."""
    return "'" + value.replace("'", "''") + "'"


def render_profile_block(shell: str, *, command_path: str = "uvpy") -> str:
    """Render the managed profile block."""
    script = render_shell_completion(shell, command_path=command_path)
    return f"{COMPLETION_MARKER_START}\n{script}\n{COMPLETION_MARKER_END}\n"


def install_completion(
    *,
    shell: str,
    profile_path: Path | None = None,
    home: Path | None = None,
    yes: bool = False,
    dry_run: bool = False,
    command_path: str = "uvpy",
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
) -> InitResult:
    """Install shell completion into the detected profile."""
    profile = profile_path or default_profile_path(shell, home=home)
    block = render_profile_block(shell, command_path=command_path)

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
