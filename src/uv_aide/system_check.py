"""Hardware and local MLX runtime eligibility checks for uv-aide AI search."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

DEFAULT_AI_MODEL = "mlx-community/Qwen3.5-9B-MLX-4bit"
DEFAULT_AI_PORT = 8080
DEFAULT_AI_BASE_URL = f"http://127.0.0.1:{DEFAULT_AI_PORT}"
MIN_LOCAL_RAM_GB = 16.0
MIN_FREE_DISK_GB = 10.0
BYTES_PER_GB = 1024**3


@dataclass(frozen=True, slots=True)
class SystemSpecs:
    """Detected hardware and local AI runtime capabilities."""

    os_name: str
    arch: str
    ram_gb: float
    free_disk_gb: float
    mlx_server_path: str | None
    server_online: bool


@dataclass(frozen=True, slots=True)
class EligibilityReport:
    """Whether the current system can safely run/download the local AI model."""

    specs: SystemSpecs
    eligible_for_local_model: bool
    reasons: tuple[str, ...]
    recommended_action: str


def detect_ram_bytes(os_name: str | None = None) -> int:
    """Detect total physical RAM in bytes using standard library only."""
    system = os_name or platform.system()
    if system == "Darwin":
        try:
            result = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode == 0:
                return int(result.stdout.strip())
        except (OSError, subprocess.SubprocessError, ValueError):
            return 0
        return 0

    if system == "Linux":
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
            for line in meminfo.splitlines():
                if line.startswith("MemTotal:"):
                    kilobytes = int(line.split()[1])
                    return kilobytes * 1024
        except (OSError, ValueError, IndexError):
            return 0
        return 0

    if system == "Windows":
        try:
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return int(stat.ullTotalPhys)
        except (AttributeError, OSError):
            return 0
        return 0

    return 0


def check_server_online(
    base_url: str = DEFAULT_AI_BASE_URL,
    *,
    timeout: float = 0.5,
) -> bool:
    """Return True if an OpenAI-compatible server responds at base_url."""
    url = f"{base_url.rstrip('/')}/v1/models"
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= int(response.status) < 300
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def detect_system_specs(
    *,
    base_url: str = DEFAULT_AI_BASE_URL,
    check_server: bool = True,
) -> SystemSpecs:
    """Collect local OS, architecture, RAM, disk, and MLX server status."""
    os_name = platform.system()
    arch = platform.machine()
    ram_bytes = detect_ram_bytes(os_name)
    ram_gb = round(ram_bytes / BYTES_PER_GB, 1) if ram_bytes > 0 else 0.0

    try:
        free_bytes = shutil.disk_usage(Path.home()).free
        free_disk_gb = round(free_bytes / BYTES_PER_GB, 1)
    except OSError:
        free_disk_gb = 0.0

    mlx_server_path = shutil.which("mlx_lm.server")
    server_online = check_server_online(base_url) if check_server else False

    return SystemSpecs(
        os_name=os_name,
        arch=arch,
        ram_gb=ram_gb,
        free_disk_gb=free_disk_gb,
        mlx_server_path=mlx_server_path,
        server_online=server_online,
    )


def evaluate_eligibility(
    specs: SystemSpecs,
    *,
    min_ram_gb: float = MIN_LOCAL_RAM_GB,
    min_disk_gb: float = MIN_FREE_DISK_GB,
    model: str = DEFAULT_AI_MODEL,
) -> EligibilityReport:
    """Gate local MLX model download and server startup on system specs."""
    reasons: list[str] = []
    is_apple_silicon = specs.os_name == "Darwin" and specs.arch.lower() in {
        "arm64",
        "aarch64",
    }

    if not is_apple_silicon:
        reasons.append(
            f"UNSUPPORTED PLATFORM: {specs.os_name}/{specs.arch} "
            "(mlx-lm requires Apple Silicon macOS arm64)"
        )
    if specs.ram_gb < min_ram_gb:
        reasons.append(
            f"INSUFFICIENT RAM: {specs.ram_gb:.1f} GB detected "
            f"(>= {min_ram_gb:.0f} GB required for {model})"
        )
    if specs.free_disk_gb < min_disk_gb:
        reasons.append(
            f"LOW DISK SPACE: {specs.free_disk_gb:.1f} GB free "
            f"(>= {min_disk_gb:.0f} GB required for model cache)"
        )

    eligible = len(reasons) == 0
    if specs.server_online:
        action = "READY: local AI server already online."
    elif not eligible:
        action = (
            "BLOCKED: local model download disabled; use offline hybrid search "
            "or point --base-url at a remote OpenAI-compatible server."
        )
    elif specs.mlx_server_path is None:
        action = "INSTALL NEEDED: run `uv tool install mlx-lm` (or `uvpy ai start`)."
    else:
        action = "READY TO LAUNCH: run `uvpy ai start`."

    return EligibilityReport(
        specs=specs,
        eligible_for_local_model=eligible,
        reasons=tuple(reasons),
        recommended_action=action,
    )


def ai_state_dir() -> Path:
    """Return the local cache directory for managed AI server state."""
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "uv-aide"


def server_pid_path() -> Path:
    """Return the PID file path for the managed mlx_lm.server process."""
    return ai_state_dir() / "mlx-server.pid"


def server_log_path() -> Path:
    """Return the log file path for the managed mlx_lm.server process."""
    return ai_state_dir() / "mlx-server.log"
