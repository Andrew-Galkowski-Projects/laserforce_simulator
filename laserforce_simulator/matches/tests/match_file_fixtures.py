"""``fps_sm5`` match files for the IMPORT-13 tests.

``fps_sm5_files/`` holds copies of that project's own made-up test files: nobody's
real callsign is in them.
"""

from __future__ import annotations

import copy
import json
from functools import cache
from pathlib import Path
from typing import Any

FILES = Path(__file__).parent / "fps_sm5_files"
S9_TDF = FILES / "s9_round1.tdf"
V4_FILE = FILES / "v4_match.json.gz"


@cache
def _s9_text() -> str:
    return (FILES / "s9_match.json").read_text(encoding="utf-8")


def s9() -> dict[str, Any]:
    """A fresh copy of the golden one-round match, to change."""
    return json.loads(_s9_text())


def two_rounds() -> dict[str, Any]:
    """The golden match with its round played again on swapped teams."""
    data = s9()
    second = copy.deepcopy(data["rounds"][0]) | {"number": 2}
    other = {"red": "blue", "blue": "red"}
    for card in second["scorecards"]["cards"]:
        card["team"] = other[card["team"]]
    teams = second["scorecards"]["teams"]
    second["scorecards"]["teams"] = {other[side]: teams[side] for side in teams}
    data["rounds"].append(second)
    return data


def as_bytes(data: dict[str, Any]) -> bytes:
    return json.dumps(data).encode()
