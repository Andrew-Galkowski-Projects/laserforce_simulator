"""UX-03a (spec #643): the Hosted settings read the provider credentials from
the environment, defaulting to "" (the provider stays hidden).

``laserforce_simulator.settings`` is imported fresh as a plain module; the
suite itself keeps running on the copy Django already loaded.
"""

from __future__ import annotations

import importlib
import sys
from types import ModuleType

import pytest

NAMES = (
    "DISCORD_CLIENT_ID",
    "DISCORD_CLIENT_SECRET",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
)
MODULE = "laserforce_simulator.settings"


def _fresh_settings(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.delitem(sys.modules, MODULE, raising=False)
    module = importlib.import_module(MODULE)
    monkeypatch.delitem(sys.modules, MODULE)
    return module


def test_each_credential_comes_from_its_env_var(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in NAMES:
        monkeypatch.setenv(name, f"env-{name.lower()}")
    hosted = _fresh_settings(monkeypatch)
    for name in NAMES:
        assert getattr(hosted, name) == f"env-{name.lower()}"


def test_unset_credentials_are_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    hosted = _fresh_settings(monkeypatch)
    for name in NAMES:
        assert getattr(hosted, name) == ""


# UX-03b (#645): Steam is switched on by a flag; its Web API key is optional.


def test_steam_settings_come_from_the_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STEAM_LINKING", "True")
    monkeypatch.setenv("STEAM_WEB_API_KEY", "env-steam-key")
    hosted = _fresh_settings(monkeypatch)
    assert hosted.STEAM_LINKING is True
    assert hosted.STEAM_WEB_API_KEY == "env-steam-key"


def test_steam_is_off_and_keyless_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STEAM_LINKING", raising=False)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
    hosted = _fresh_settings(monkeypatch)
    assert hosted.STEAM_LINKING is False
    assert hosted.STEAM_WEB_API_KEY == ""
