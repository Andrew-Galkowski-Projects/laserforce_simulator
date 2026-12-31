"""IMPORT-02 -- load ``fps_sm5`` maps as Arena maps (spec #629).

``fps_sm5``'s ``scripts/map_export.py <key>`` writes ``<key>.png`` and
``<key>_lfsim.json``. ``load_fps_map`` turns such a pair into an ``ArenaMap``
with its confirmed zone config, bases and spawns, and keeps its **Map key** and
**World grid**. An imported game finds its map with ``arena_map_for_key`` and
places its recorded positions with ``world_to_map``.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.db import transaction
from PIL import Image as PILImage

from . import services
from .forms import ZoneConfigForm
from .models import (
    ArenaMap,
    BaseSightLineConfig,
    HeavyStrongSpotsConfig,
    MapCellRankingConfig,
    SightLineConfig,
)

#: The exports committed with the repo.
DEFAULT_FOLDER: Path = settings.BASE_DIR.parent / "data" / "maps" / "fps_sm5"

#: CAL-18: the site of each committed map of a real arena. Set when the map is first
#: loaded, so a later load keeps a site changed by hand.
_SITES: dict[str, str] = {"loveland": "Loveland", "san_marcos_test": "San Marcos"}

#: Decimals kept before a floor, so float error can't drop a point that sits on
#: a Cell or pixel line into the one before it.
_SNAP_DECIMALS = 6
#: Lower case, as ``fps_sm5``'s keys are: on Windows ``Greybox`` would open the
#: ``greybox`` files and load a second map. 64 keeps the image's name within
#: ``ArenaMap.image``.
_MAP_KEY_RE = re.compile(r"[a-z0-9_-]{1,64}")
#: Every export has these. The PUT's Form lets all but ``zone_size`` be absent,
#: which would silently drop a loaded map's bases or spawns.
_ZONE_CONFIG_FIELDS = (
    "zone_size",
    "zones",
    "wall_meta",
    "red_spawn",
    "blue_spawn",
    "bases",
)
_SPAWN_FIELDS = frozenset({"red_spawn", "blue_spawn", "spawn_user_edited"})


class FpsMapError(ValueError):
    """The export is missing or can't be used; nothing was changed."""


class MapPoint(NamedTuple):
    """A world point on a map's image and Cell grid."""

    x_px: int
    y_px: int
    row: int
    col: int


class FpsMapLoad(NamedTuple):
    """What ``load_fps_map`` did."""

    arena_map: ArenaMap
    created: bool
    round_count: int
    sight_lines_cleared: bool


class _Export(NamedTuple):
    """A checked export."""

    fields: dict[str, Any]
    zone_config: dict[str, Any]
    png: bytes


# ---------------------------------------------------------------------------
# Lookup and conversion
# ---------------------------------------------------------------------------


def arena_map_for_key(map_key: str) -> ArenaMap | None:
    """The Arena map loaded from the ``fps_sm5`` map ``map_key``, if any."""
    return ArenaMap.objects.filter(map_key=map_key).first()


def _line_and_pixel(offset_m: float, world_grid: Mapping[str, float]) -> tuple:
    """The (Cell index, pixel) ``offset_m`` metres from the grid's edge."""
    cells = round(offset_m / world_grid["cell_m"], _SNAP_DECIMALS)
    pixels = round(cells * world_grid["cell_px"], _SNAP_DECIMALS)
    return math.floor(cells), math.floor(pixels)


def world_to_map(world_grid: Mapping[str, float], x: float, z: float) -> MapPoint:
    """The pixel and Cell of the world point ``(x, z)``, in metres.

    ``world_grid`` is ``ArenaMap.world_grid``. World +x is right on the image and
    +z is down. A point off the grid is not clamped: its numbers are negative or
    past the edge.
    """
    col, x_px = _line_and_pixel(x - world_grid["x0"], world_grid)
    row, y_px = _line_and_pixel(z - world_grid["z0"], world_grid)
    return MapPoint(x_px=x_px, y_px=y_px, row=row, col=col)


# ---------------------------------------------------------------------------
# Reading and checking an export
# ---------------------------------------------------------------------------


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise FpsMapError(f"Cannot read {path}: {error.strerror}") from error


def _object(value: Any, name: str) -> dict:
    if not isinstance(value, dict):
        raise FpsMapError(f"{name} is missing or is not an object")
    return value


def _is_finite(value: float) -> bool:
    try:
        return math.isfinite(value)
    except OverflowError:  # a whole number too big for a float
        return False


def _number(data: dict, name: str, *, positive: bool = False) -> float:
    value = data.get(name)
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not _is_finite(value)
        or (positive and value <= 0)
    ):
        kind = "a number above 0" if positive else "a finite number"
        raise FpsMapError(f"{name} must be {kind}, not {value!r}")
    return value


def _count(data: dict, name: str) -> int:
    value = _number(data, name, positive=True)
    if value != int(value):
        raise FpsMapError(f"{name} must be a whole number, not {value!r}")
    return int(value)


def _checked_world_grid(value: Any) -> dict[str, float]:
    world = _object(value, "world")
    return {
        "x0": _number(world, "x0"),
        "z0": _number(world, "z0"),
        "cell_m": _number(world, "cell_m", positive=True),
        "cell_px": _count(world, "cell_px"),
        "cols": _count(world, "cols"),
        "rows": _count(world, "rows"),
    }


def _checked_zone_config(value: Any, world: Mapping[str, float]) -> dict[str, Any]:
    """``save_zone_config``'s arguments, checked by the zone-config PUT's Form."""
    data = _object(value, "zone_config")
    missing = [name for name in _ZONE_CONFIG_FIELDS if name not in data]
    if missing:
        raise FpsMapError(f"zone_config is missing {', '.join(missing)}")
    form = ZoneConfigForm(data=data)
    if not form.is_valid():
        raise FpsMapError(f"zone_config is not valid: {form.errors.as_json()}")
    config = form.cleaned_data
    if config["zone_size"] != world["cell_px"]:
        raise FpsMapError("zone_size and the world block's cell_px differ")
    zones = config["zones"] or [[]]
    if (len(zones), len(zones[0])) != (world["rows"], world["cols"]):
        raise FpsMapError("zones do not fit the world block's rows and cols")
    return config


def _png_size(png: bytes) -> tuple[int, int]:
    try:
        with PILImage.open(io.BytesIO(png), formats=["PNG"]) as img:
            img.load()
            return img.size
    except (
        OSError,
        SyntaxError,
        ValueError,
        PILImage.DecompressionBombError,
    ) as error:
        raise FpsMapError(f"The image is not a readable PNG: {error}") from error


def _checked_export(data: dict, png: bytes) -> _Export:
    """The export's fields, each checked, and checked against one another."""
    name = data.get("name")
    max_length = ArenaMap._meta.get_field("name").max_length
    if not isinstance(name, str) or not name.strip() or len(name) > max_length:
        raise FpsMapError(f"name must be 1 to {max_length} characters")
    world = _checked_world_grid(data.get("world"))
    size = (world["cols"] * world["cell_px"], world["rows"] * world["cell_px"])
    stated = (_count(data, "img_width"), _count(data, "img_height"))
    if not size == stated == _png_size(png):
        raise FpsMapError("The image, its stated size and the world block differ")
    return _Export(
        fields={
            "name": name,
            "img_width": stated[0],
            "img_height": stated[1],
            "feet_per_pixel": _number(data, "feet_per_pixel", positive=True),
            "world_grid": world,
        },
        zone_config=_checked_zone_config(data.get("zone_config"), world),
        png=png,
    )


def _read_export(map_key: str, folder: Path) -> _Export:
    """The checked pair for ``map_key`` in ``folder``; ``FpsMapError`` otherwise."""
    if _MAP_KEY_RE.fullmatch(map_key) is None:
        raise FpsMapError(
            f"{map_key!r} is not a map key (a-z, digits, _ and -, 64 at most)"
        )
    json_path = folder / f"{map_key}_lfsim.json"
    json_bytes = _read(json_path)
    png = _read(folder / f"{map_key}.png")
    try:
        data = json.loads(json_bytes)
    except ValueError as error:
        raise FpsMapError(f"{json_path} is not valid JSON: {error}") from error
    return _checked_export(_object(data, "The export"), png)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _store_image(arena_map: ArenaMap, png: bytes) -> None:
    """Point ``arena_map`` at a stored copy of ``png``.

    The name holds the content's hash, so an unchanged image is not written
    again and a changed one never overwrites the file still in use. That file is
    deleted once the reload commits, as ``delete_map`` does.
    """
    storage: Storage = arena_map.image.storage
    old_name = arena_map.image.name
    digest = hashlib.sha256(png).hexdigest()[:12]
    name = f"maps/fps_{arena_map.map_key}_{digest}.png"
    if not storage.exists(name):
        name = storage.save(name, ContentFile(png))
    arena_map.image = name
    if old_name and old_name != name:
        transaction.on_commit(lambda: storage.delete(old_name))


def _sight_line_inputs(arena_map: ArenaMap) -> tuple:
    """What the map's sight lines depend on: its grid, without the spawns, and
    its bases."""
    config = arena_map.latest_confirmed_config()
    if config is None:
        return ()
    grid = {k: v for k, v in config.zone_data.items() if k not in _SPAWN_FIELDS}
    bases = list(
        arena_map.base_configs.order_by("base_type").values_list(
            "base_type", "x_px", "y_px"
        )
    )
    return config.zone_size, grid, bases


def _clear_sight_lines(arena_map: ArenaMap) -> bool:
    """Delete the sight lines and all that is computed from them; whether there
    were any."""
    deleted = 0
    for related in (
        SightLineConfig,
        BaseSightLineConfig,
        MapCellRankingConfig,
        HeavyStrongSpotsConfig,
    ):
        deleted += related.objects.filter(arena_map=arena_map).delete()[0]
    return deleted > 0


@transaction.atomic
def load_fps_map(map_key: str, folder: Path) -> FpsMapLoad:
    """Create or update the Arena map ``map_key`` from the export in ``folder``.

    A known key updates its row in place, so its Rounds stay attached; map
    editor changes are replaced. Sight lines are deleted when the grid or a base
    changed. Raises ``FpsMapError``, changing nothing, when the export is
    missing or not valid.
    """
    export = _read_export(map_key, folder)
    arena_map = arena_map_for_key(map_key)
    created = arena_map is None
    if arena_map is None:
        arena_map = ArenaMap(map_key=map_key, site=_SITES.get(map_key, ""))
    for field, value in export.fields.items():
        setattr(arena_map, field, value)
    _store_image(arena_map, export.png)
    arena_map.save()

    before = _sight_line_inputs(arena_map)
    # save_zone_config carries elevation and spawns over from a confirmed config.
    arena_map.zone_configs.filter(confirmed=True).update(confirmed=False)
    services.save_zone_config(arena_map, **export.zone_config)
    cleared = _sight_line_inputs(arena_map) != before and _clear_sight_lines(arena_map)
    return FpsMapLoad(arena_map, created, arena_map.game_rounds.count(), cleared)
