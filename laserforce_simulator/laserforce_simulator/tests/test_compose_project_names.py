"""Docker Compose replaces the containers of a stack with the same project name, so the
development stack must never share one with the self-host stack."""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]


def _project_name(filename: str) -> str | None:
    text = (_ROOT / filename).read_text(encoding="utf-8")
    match = re.search(r"^name: (\S+)$", text, re.MULTILINE)
    return match[1] if match else None


def test_development_and_self_host_are_separate_projects() -> None:
    development = _project_name("docker-compose.yml")
    self_host = _project_name("docker-compose.selfhost.yml")
    assert development and self_host
    assert development != self_host
