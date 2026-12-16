from __future__ import annotations

from pathlib import Path


def project_root() -> Path:
    """Return the PlanForge repository root when running from source, or cwd otherwise."""
    candidate = Path(__file__).resolve().parents[3]
    if (candidate / "pyproject.toml").exists():
        return candidate
    return Path.cwd()


def get_output_dir(*parts: str, base_dir: str | Path | None = None) -> Path:
    """Resolve and create an organized output directory (defaults to <root>/out/<parts>)."""
    root = Path(base_dir) if base_dir is not None else (project_root() / "out")
    target = root.joinpath(*parts) if parts else root
    target.mkdir(parents=True, exist_ok=True)
    return target
