"""DESK-04: what ``desktop/laserforce.spec`` puts in the Desktop build.

The spec is run with stand-ins for PyInstaller's spec globals and
``PyInstaller.utils.hooks`` (neither the suite nor CI's Python jobs install
PyInstaller), so the test reads the data files it hands to ``Analysis``.
The frozen smoke in CI's ``desktop`` job checks the same files from inside
the built app.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import pytest

from core.services import _DEFAULT_MAPS
from matches import tournament_templates as templates_module

REPO = Path(__file__).resolve().parents[3]
SPEC = REPO / "desktop" / "laserforce.spec"
SMOKE = REPO / "desktop" / "smoke.py"


def test_the_smoke_expects_the_seeded_default_maps() -> None:
    # smoke.py is stdlib-only and cannot import _DEFAULT_MAPS, so its copy of
    # the names (as GET /api/maps/ sorts them) is held in step here.
    import importlib.util

    spec = importlib.util.spec_from_file_location("desk04_smoke", SMOKE)
    assert spec is not None and spec.loader is not None
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    assert smoke.DEFAULT_MAP_NAMES == sorted(name for name, _file in _DEFAULT_MAPS)


def _run_spec(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Run the spec; the ``datas`` it passes to ``Analysis``."""
    hooks = types.ModuleType("PyInstaller.utils.hooks")
    hooks.collect_data_files = lambda *args, **kwargs: []  # type: ignore[attr-defined]
    hooks.collect_submodules = lambda *args, **kwargs: []  # type: ignore[attr-defined]
    for name in ("PyInstaller", "PyInstaller.utils"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)

    analyses: list[dict[str, Any]] = []

    class Analysis:
        def __init__(self, scripts: list[str], **kwargs: Any) -> None:
            analyses.append(kwargs)
            self.pure = self.scripts = self.binaries = self.datas = []

    def stand_in(*args: Any, **kwargs: Any) -> None:
        return None

    spec_globals = {
        "SPECPATH": str(SPEC.parent),
        "Analysis": Analysis,
        "PYZ": stand_in,
        "EXE": stand_in,
        "COLLECT": stand_in,
    }
    exec(compile(SPEC.read_text(encoding="utf-8"), str(SPEC), "exec"), spec_globals)
    [analysis] = analyses
    return [(str(Path(src)), dest) for src, dest in analysis["datas"]]


@pytest.fixture
def build_info(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    # desktop/build.ps1 writes the file and names it in LF_BUILD_INFO.
    path = tmp_path / "build_info.json"
    monkeypatch.setenv("LF_BUILD_INFO", str(path))
    return path


def test_the_build_bundles_only_the_two_default_map_images(
    monkeypatch: pytest.MonkeyPatch, build_info: Path
) -> None:
    datas = _run_spec(monkeypatch)
    maps = sorted(entry for entry in datas if entry[1] == "default_maps")
    folder = REPO / "Screenshots_and_video_examples"
    assert maps == sorted(
        (str(folder / filename), "default_maps") for _name, filename in _DEFAULT_MAPS
    )
    assert all(Path(src).is_file() for src, _dest in maps)


def test_the_build_bundles_the_tournament_templates_beside_their_module(
    monkeypatch: pytest.MonkeyPatch, build_info: Path
) -> None:
    # matches.tournament_templates reads data/ next to its own __file__.
    source = str(templates_module._DATA_FILE)
    dest = {src: dest for src, dest in _run_spec(monkeypatch)}[source]
    assert Path(dest) == Path("matches/data")
    assert Path(source).is_file()


def test_the_build_bundles_the_build_record_at_the_root(
    monkeypatch: pytest.MonkeyPatch, build_info: Path
) -> None:
    assert (str(build_info), ".") in _run_spec(monkeypatch)


def test_the_build_refuses_to_run_without_a_build_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A PyInstaller run that skipped build.ps1 would ship no build record.
    monkeypatch.delenv("LF_BUILD_INFO", raising=False)
    with pytest.raises(KeyError, match="LF_BUILD_INFO"):
        _run_spec(monkeypatch)


def test_the_build_bundles_the_simulator_source_for_live_rounds(
    monkeypatch: pytest.MonkeyPatch, build_info: Path
) -> None:
    # matches.live_bundle reads these .py files next to its own __file__.
    matches = Path(templates_module.__file__).parent
    datas = _run_spec(monkeypatch)
    for folder in ("sim_helpers", "simulation"):
        source = str(matches / folder / "*.py")
        assert Path({src: dest for src, dest in datas}[source]) == Path(
            "matches", folder
        )
    assert (str(matches / "live_round.py"), "matches") in datas
