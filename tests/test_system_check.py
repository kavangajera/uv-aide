"""Tests for hardware eligibility and local MLX server checks."""

from uv_aide.system_check import SystemSpecs, evaluate_eligibility


def test_apple_silicon_16gb_is_eligible() -> None:
    specs = SystemSpecs(
        os_name="Darwin",
        arch="arm64",
        ram_gb=16.0,
        free_disk_gb=40.0,
        mlx_server_path="/Users/test/.local/bin/mlx_lm.server",
        server_online=False,
    )

    report = evaluate_eligibility(specs)

    assert report.eligible_for_local_model is True
    assert report.reasons == ()
    assert "uvpy ai start" in report.recommended_action


def test_apple_silicon_8gb_is_blocked() -> None:
    specs = SystemSpecs(
        os_name="Darwin",
        arch="arm64",
        ram_gb=8.0,
        free_disk_gb=40.0,
        mlx_server_path=None,
        server_online=False,
    )

    report = evaluate_eligibility(specs)

    assert report.eligible_for_local_model is False
    assert any("INSUFFICIENT RAM" in reason for reason in report.reasons)
    assert "BLOCKED" in report.recommended_action


def test_linux_x86_is_blocked_for_local_mlx() -> None:
    specs = SystemSpecs(
        os_name="Linux",
        arch="x86_64",
        ram_gb=32.0,
        free_disk_gb=100.0,
        mlx_server_path=None,
        server_online=False,
    )

    report = evaluate_eligibility(specs)

    assert report.eligible_for_local_model is False
    assert any("UNSUPPORTED PLATFORM" in reason for reason in report.reasons)


def test_low_disk_space_is_blocked() -> None:
    specs = SystemSpecs(
        os_name="Darwin",
        arch="arm64",
        ram_gb=16.0,
        free_disk_gb=4.5,
        mlx_server_path="/opt/homebrew/bin/mlx_lm.server",
        server_online=False,
    )

    report = evaluate_eligibility(specs)

    assert report.eligible_for_local_model is False
    assert any("LOW DISK SPACE" in reason for reason in report.reasons)


def test_already_online_server_reports_ready() -> None:
    specs = SystemSpecs(
        os_name="Linux",
        arch="x86_64",
        ram_gb=8.0,
        free_disk_gb=2.0,
        mlx_server_path=None,
        server_online=True,
    )

    report = evaluate_eligibility(specs)

    assert "READY" in report.recommended_action
