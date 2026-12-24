"""Tests for shell profile initialization."""

from uv_aide.cli import uvpy_main
from uv_aide.shell_init import (
    COMPLETION_MARKER_END,
    COMPLETION_MARKER_START,
    detect_parent_shell,
    detect_shell,
    install_completion,
    normalize_shell_name,
    render_shell_completion,
)


def test_detect_shell_uses_windows_powershell_default() -> None:
    shell = detect_shell(env={}, platform="win32")

    assert shell == "powershell"


def test_detect_shell_reads_posix_shell_name() -> None:
    shell = detect_shell(env={"SHELL": "/bin/zsh"}, platform="linux")

    assert shell == "zsh"


def test_detect_shell_reads_explicit_uvpy_shell_override() -> None:
    shell = detect_shell(env={"UVPY_SHELL": "pwsh.exe"}, platform="win32")

    assert shell == "pwsh"


def test_detect_shell_uses_parent_process_when_shell_env_is_missing(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "uv_aide.shell_init.detect_parent_shell",
        lambda platform_name: "fish",
    )

    shell = detect_shell(env={}, platform="linux")

    assert shell == "fish"


def test_normalize_shell_name_accepts_supported_shell_process_names() -> None:
    assert normalize_shell_name("powershell.exe") == "powershell"
    assert normalize_shell_name("/bin/zsh") == "zsh"
    assert normalize_shell_name("python") is None


def test_detect_parent_shell_returns_none_when_process_lookup_fails(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "uv_aide.shell_init.detect_posix_parent_shell",
        lambda pid: None,
    )

    shell = detect_parent_shell("linux")

    assert shell is None


def test_render_shell_completion_supports_common_shells() -> None:
    assert "& 'uvpy' completion powershell | Invoke-Expression" in (
        render_shell_completion("powershell")
    )
    assert "complete -F _uvpy_uv_completion uv" in (
        render_shell_completion("bash")
    )
    zsh_completion = render_shell_completion("zsh")
    fish_completion = render_shell_completion("fish")
    assert "--format zsh" in zsh_completion
    assert "zmodload -i zsh/complist" in zsh_completion
    assert "menu select=1" in zsh_completion
    assert "UV-AIDE // PKG RADAR" in zsh_completion
    assert "list-colors" in zsh_completion
    assert "ma=48;5;22;38;5;120;1" in zsh_completion
    assert "_describe -t uvpy-packages 'packages' packages -V uvpy-packages" in (
        zsh_completion
    )
    assert "compdef _uvpy_uv_completion uv" in zsh_completion
    assert "--format fish" in fish_completion
    assert "complete -c uv -f" in fish_completion


def test_install_completion_writes_managed_block(tmp_path) -> None:
    profile_path = tmp_path / ".bashrc"

    result = install_completion(shell="bash", profile_path=profile_path, yes=True)

    content = profile_path.read_text(encoding="utf-8")
    assert result.changed is True
    assert COMPLETION_MARKER_START in content
    assert COMPLETION_MARKER_END in content
    assert "'uvpy' _complete add" in content


def test_install_completion_uses_current_command_path(tmp_path) -> None:
    profile_path = tmp_path / "profile.ps1"
    command_path = r"C:\project\.venv\Scripts\uvpy.exe"

    result = install_completion(
        shell="powershell",
        profile_path=profile_path,
        yes=True,
        command_path=command_path,
    )

    content = profile_path.read_text(encoding="utf-8")
    assert result.changed is True
    assert f"& '{command_path}' completion powershell | Invoke-Expression" in content


def test_install_completion_can_enable_powershell_tab_ui(tmp_path) -> None:
    profile_path = tmp_path / "profile.ps1"

    result = install_completion(
        shell="powershell",
        profile_path=profile_path,
        yes=True,
        command_path="uvpy",
        tab_ui=True,
    )

    content = profile_path.read_text(encoding="utf-8")
    assert result.changed is True
    assert "Set-PSReadLineKeyHandler -Key Tab" in content
    assert "Invoke-UvpyTabUi" in content
    assert "PACKAGE             CATEGORY       DESCRIPTION" in content
    assert "'>'" in content
    assert "UV-AIDE // PKG RADAR" in content
    assert "SupportsVirtualTerminal" in content


def test_install_completion_can_enable_zsh_tab_ui(tmp_path) -> None:
    profile_path = tmp_path / ".zshrc"

    result = install_completion(
        shell="zsh",
        profile_path=profile_path,
        yes=True,
        command_path="uvpy",
        tab_ui=True,
    )

    content = profile_path.read_text(encoding="utf-8")
    assert result.changed is True
    assert "zle -N _uvpy_tab_ui" in content
    assert "bindkey '^I' _uvpy_tab_ui" in content
    assert "--pick --limit 10" in content


def test_install_completion_is_idempotent(tmp_path) -> None:
    profile_path = tmp_path / ".bashrc"

    first_result = install_completion(shell="bash", profile_path=profile_path, yes=True)
    second_result = install_completion(
        shell="bash",
        profile_path=profile_path,
        yes=True,
    )

    assert first_result.changed is True
    assert second_result.changed is False


def test_uvpy_init_updates_explicit_profile(capsys, tmp_path) -> None:
    profile_path = tmp_path / "profile.ps1"

    exit_code = uvpy_main(
        ["init", "--shell", "powershell", "--profile", str(profile_path), "--yes"]
    )

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "Shell profile updated." in output
    assert "Restart your shell" in output
    assert "completion powershell | Invoke-Expression" in profile_path.read_text(
        encoding="utf-8"
    )


def test_uvpy_init_enables_tab_ui_by_default(capsys, tmp_path) -> None:
    profile_path = tmp_path / ".zshrc"

    exit_code = uvpy_main(
        ["init", "--shell", "zsh", "--profile", str(profile_path), "--yes"]
    )

    output = capsys.readouterr().out
    content = profile_path.read_text(encoding="utf-8")
    assert exit_code == 0
    assert "Shell profile updated." in output
    assert "zle -N _uvpy_tab_ui" in content
    assert "bindkey '^I' _uvpy_tab_ui" in content


def test_uvpy_init_can_disable_tab_ui(capsys, tmp_path) -> None:
    profile_path = tmp_path / ".zshrc"

    exit_code = uvpy_main(
        [
            "init",
            "--shell",
            "zsh",
            "--profile",
            str(profile_path),
            "--yes",
            "--no-tab-ui",
        ]
    )

    output = capsys.readouterr().out
    content = profile_path.read_text(encoding="utf-8")
    assert exit_code == 0
    assert "Shell profile updated." in output
    assert "_uvpy_tab_ui" not in content


def test_uvpy_init_can_enable_tab_ui(capsys, tmp_path) -> None:
    profile_path = tmp_path / "profile.ps1"

    exit_code = uvpy_main(
        [
            "init",
            "--shell",
            "powershell",
            "--profile",
            str(profile_path),
            "--yes",
            "--tab-ui",
        ]
    )

    output = capsys.readouterr().out
    content = profile_path.read_text(encoding="utf-8")
    assert exit_code == 0
    assert "Shell profile updated." in output
    assert "Set-PSReadLineKeyHandler -Key Tab" in content


def test_uvpy_init_requires_yes_in_non_interactive_mode(capsys, tmp_path) -> None:
    profile_path = tmp_path / "profile.ps1"

    exit_code = uvpy_main(
        ["init", "--shell", "powershell", "--profile", str(profile_path)]
    )

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "Refusing to edit a shell profile without --yes." in output
    assert not profile_path.exists()
