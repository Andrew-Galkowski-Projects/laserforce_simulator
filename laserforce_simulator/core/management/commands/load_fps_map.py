"""IMPORT-02 -- load an ``fps_sm5`` map as an Arena map.

    python manage.py load_fps_map greybox
    python manage.py load_fps_map greybox --from <folder of a fresh export>

The export is ``fps_sm5``'s ``python scripts/map_export.py <key> --out <dir>``.
Loading a key again updates its map; see ``core.fps_maps.load_fps_map``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from core.fps_maps import DEFAULT_FOLDER, FpsMapError, load_fps_map
from core.services import ensure_default_maps


class Command(BaseCommand):
    help = "Load an fps_sm5 map export as an Arena map, or update the loaded one."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("map_key", help="the fps_sm5 map key, e.g. greybox")
        parser.add_argument(
            "--from",
            dest="folder",
            type=Path,
            default=DEFAULT_FOLDER,
            help="folder holding <key>.png and <key>_lfsim.json "
            "(default: data/maps/fps_sm5)",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        # The map list adds the default maps only while there are no maps at all,
        # so a first map loaded here would keep them out for good.
        ensure_default_maps()
        try:
            loaded = load_fps_map(options["map_key"], options["folder"])
        except FpsMapError as error:
            raise CommandError(str(error)) from error
        arena_map = loaded.arena_map
        grid = arena_map.world_grid
        verb = "Created" if loaded.created else "Updated"
        self.stdout.write(
            f"{verb} Arena map {arena_map.pk}, {arena_map.name} "
            f"({arena_map.map_key}): {grid['rows']} rows x {grid['cols']} columns."
        )
        self.stdout.write(f"Rounds on this map: {loaded.round_count}")
        if loaded.sight_lines_cleared:
            self.stdout.write(
                "Sight lines cleared: the grid or a base changed. Compute them "
                "again in the map editor before simulating on this map."
            )
