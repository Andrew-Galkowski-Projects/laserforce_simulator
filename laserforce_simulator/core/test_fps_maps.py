"""IMPORT-02 -- loading ``fps_sm5`` maps as Arena maps (spec #629).

Everything goes through the seam (``core.fps_maps``), the ``load_fps_map``
command and the API, with real files in a temporary ``MEDIA_ROOT``.
"""

from __future__ import annotations

import copy
import io
import json
import shutil
import struct
import tempfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import transaction
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from PIL import Image as PILImage
from rest_framework.test import APIClient

from core import services
from core.fps_maps import (
    DEFAULT_FOLDER,
    FpsMapError,
    FpsMapLoad,
    MapPoint,
    arena_map_for_key,
    load_fps_map,
    world_to_map,
)
from core.map_test_fixtures import TempMediaMixin, png_upload
from core.models import (
    ArenaMap,
    BaseSightLineConfig,
    HeavyStrongSpotsConfig,
    MapCellRankingConfig,
    SightLineConfig,
)
from matches.models import GameRound

COMMITTED_KEYS = ("greybox", "san_marcos_test", "fun_warehouse", "loveland")

#: A 5 x 4 arena: a low wall (4) and a windowed wall (5) inside high walls.
EXPORT: dict[str, Any] = {
    "name": "Tiny arena",
    "img_width": 100,
    "img_height": 80,
    "feet_per_pixel": 0.05,
    "zone_config": {
        "zone_size": 20,
        "zones": [[0, 0, 0, 0, 0], [0, 1, 4, 1, 0], [0, 1, 5, 1, 0], [0, 0, 0, 0, 0]],
        "wall_meta": {"2,2": {"facing": "E"}},
        "red_spawn": [[1, 1]],
        "blue_spawn": [[2, 3]],
        "spawn_user_edited": True,
        "bases": [
            {"type": "red", "x_px": 30, "y_px": 30},
            {"type": "blue", "x_px": 70, "y_px": 50},
        ],
    },
    "world": {
        "x0": -1.0,
        "z0": -2.0,
        "cell_m": 0.3048,
        "cell_px": 20,
        "cols": 5,
        "rows": 4,
    },
}

#: The four models ``load_fps_map`` clears, with one row's fields each.
SIGHT_LINE_ROWS: tuple[tuple[Any, dict[str, Any]], ...] = (
    (SightLineConfig, {"sight_data": {"1,1": ["1,3"]}}),
    (BaseSightLineConfig, {"base_type": "red", "visible_cells": [[1, 1]]}),
    (MapCellRankingConfig, {"ranked_cells": [[1, 1]]}),
    (HeavyStrongSpotsConfig, {"cells": [[1, 1]]}),
)


def committed_export(map_key: str) -> dict:
    path = DEFAULT_FOLDER / f"{map_key}_lfsim.json"
    return json.loads(path.read_text(encoding="utf-8"))


def export_png(width: int = 100, height: int = 80, wall: str = "#808080") -> bytes:
    """A white image with one 20 px low wall, small enough for the black and
    white processing to erase."""
    img = PILImage.new("RGB", (width, height), "white")
    img.paste(wall, (40, 20, 60, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestWorldToMap(SimpleTestCase):
    """D3: a world point to an image pixel and a Cell."""

    def test_greybox_bases_line_falls_in_row_34(self) -> None:
        # fps_sm5 docs/match_file.md: z 0 is the line between rows 33 and 34.
        grid = committed_export("greybox")["world"]
        self.assertEqual(world_to_map(grid, 0.0, 0.0), MapPoint(1010, 680, 34, 50))

    def test_a_point_on_a_cell_line_is_not_lost_to_float_error(self) -> None:
        # Unrounded, (0 + 28.3464) / 0.3048 is just under 93.
        grid = committed_export("san_marcos_test")["world"]
        point = world_to_map(grid, 0.0, 0.0)
        self.assertEqual((point.row, point.y_px), (93, 1860))

    def test_every_cell_line_starts_its_cell(self) -> None:
        for key in COMMITTED_KEYS:
            grid = committed_export(key)["world"]
            size = grid["cell_m"]
            # One past the last Cell: the grid's far edge.
            cells = range(max(grid["rows"], grid["cols"]) + 1)
            with self.subTest(key=key):
                self.assertEqual(
                    [
                        world_to_map(grid, grid["x0"] + i * size, grid["z0"] + i * size)
                        for i in cells
                    ],
                    [MapPoint(i * 20, i * 20, i, i) for i in cells],
                )

    def test_the_grids_corners(self) -> None:
        for key in COMMITTED_KEYS:
            data = committed_export(key)
            grid = data["world"]
            right = grid["x0"] + grid["cols"] * grid["cell_m"]
            bottom = grid["z0"] + grid["rows"] * grid["cell_m"]
            with self.subTest(key=key):
                self.assertEqual(
                    world_to_map(grid, grid["x0"], grid["z0"]), MapPoint(0, 0, 0, 0)
                )
                self.assertEqual(
                    world_to_map(grid, right - 0.001, bottom - 0.001),
                    MapPoint(
                        data["img_width"] - 1,
                        data["img_height"] - 1,
                        grid["rows"] - 1,
                        grid["cols"] - 1,
                    ),
                )

    def test_pixel_and_cell_agree_at_centimetre_steps(self) -> None:
        # The recorded positions are written to 2 decimals.
        grid = committed_export("fun_warehouse")["world"]
        for i in range(-4000, 4000, 7):
            point = world_to_map(grid, i / 100, i / 100)
            self.assertEqual(
                (point.y_px // 20, point.x_px // 20), (point.row, point.col)
            )

    def test_a_point_on_a_pixel_line_is_not_lost_to_float_error(self) -> None:
        # 0.29 cells is pixel 29, but 0.29 * 100 is 28.999999999999996.
        grid = {"x0": 0.0, "z0": 0.0, "cell_m": 1.0, "cell_px": 100}
        self.assertEqual(world_to_map(grid, 0.29, 0.29), MapPoint(29, 29, 0, 0))

    def test_x_is_the_column_and_z_the_row(self) -> None:
        grid = {"x0": -1.0, "z0": -2.0, "cell_m": 0.5, "cell_px": 10}
        self.assertEqual(world_to_map(grid, 0.6, 0.1), MapPoint(32, 42, 4, 3))

    def test_points_off_the_grid_are_not_clamped(self) -> None:
        grid = {"x0": 0.0, "z0": 0.0, "cell_m": 1.0, "cell_px": 20}
        grid |= {"cols": 5, "rows": 5}
        self.assertEqual(world_to_map(grid, -0.5, -1.5), MapPoint(-10, -30, -2, -1))
        self.assertEqual(world_to_map(grid, 7.25, 5.0), MapPoint(145, 100, 5, 7))


class ExportMixin(TempMediaMixin):
    """A temp export folder beside the temp ``MEDIA_ROOT``."""

    def setUp(self) -> None:
        super().setUp()
        self.folder = Path(tempfile.mkdtemp(prefix="import02-export-"))
        self.addCleanup(shutil.rmtree, self.folder, True)  # type: ignore[attr-defined]
        self.write()

    def write(
        self,
        edit: Callable[[dict], Any] | None = None,
        *,
        key: str = "tiny",
        png: bytes | None = None,
    ) -> None:
        data = copy.deepcopy(EXPORT)
        if edit is not None:
            edit(data)
        (self.folder / f"{key}_lfsim.json").write_text(
            json.dumps(data), encoding="utf-8"
        )
        (self.folder / f"{key}.png").write_bytes(png or export_png())

    def load(self, key: str = "tiny") -> FpsMapLoad:
        """Load, running the ``on_commit`` file clean-up."""
        with self.captureOnCommitCallbacks(execute=True):  # type: ignore[attr-defined]
            return load_fps_map(key, self.folder)


class TestLoad(ExportMixin, TestCase):
    def test_a_new_map_takes_everything_from_the_export(self) -> None:
        loaded = self.load()
        arena_map = ArenaMap.objects.get()
        self.assertEqual(loaded, FpsMapLoad(arena_map, True, 0, False))
        self.assertEqual(arena_map.map_key, "tiny")
        self.assertEqual(arena_map.world_grid, EXPORT["world"])
        self.assertEqual(arena_map.name, "Tiny arena")
        self.assertEqual((arena_map.img_width, arena_map.img_height), (100, 80))
        self.assertEqual(arena_map.feet_per_pixel, 0.05)
        self.assertFalse(arena_map.is_default)
        with arena_map.image.open("rb") as stored:
            self.assertEqual(stored.read(), export_png())

        config = services.get_zone_config(arena_map)
        bases = config.pop("bases")
        expected = {k: v for k, v in EXPORT["zone_config"].items() if k != "bases"}
        self.assertEqual(config, {**expected, "elevation": None})
        self.assertCountEqual(bases, EXPORT["zone_config"]["bases"])

    def test_every_committed_map_loads_with_its_bases_and_spawns(self) -> None:
        for key in COMMITTED_KEYS:
            with self.subTest(key=key):
                data = committed_export(key)
                arena_map = load_fps_map(key, DEFAULT_FOLDER).arena_map
                config = services.get_zone_config(arena_map)
                fields = ("zone_size", "zones", "wall_meta", "red_spawn", "blue_spawn")
                for field in fields:
                    self.assertEqual(config[field], data["zone_config"][field])
                self.assertCountEqual(config["bases"], data["zone_config"]["bases"])
                self.assertEqual(arena_map.world_grid, data["world"])
                self.assertEqual(
                    (arena_map.img_width, arena_map.img_height),
                    (data["img_width"], data["img_height"]),
                )


class TestSite(ExportMixin, TestCase):
    def test_a_real_arena_gets_its_site_once(self) -> None:
        """CAL-18: a later load keeps a site changed by hand."""
        arena_map = load_fps_map("loveland", DEFAULT_FOLDER).arena_map
        self.assertEqual(arena_map.site, "Loveland")
        arena_map.site = "Elsewhere"
        arena_map.save(update_fields=["site"])
        load_fps_map("loveland", DEFAULT_FOLDER)
        arena_map.refresh_from_db()
        self.assertEqual(arena_map.site, "Elsewhere")

    def test_a_made_up_arena_has_none(self) -> None:
        self.assertEqual(load_fps_map("greybox", DEFAULT_FOLDER).arena_map.site, "")


class TestLookup(ExportMixin, TestCase):
    def test_finds_the_map_by_its_exact_key(self) -> None:
        arena_map = self.load().arena_map
        self.assertEqual(arena_map_for_key("tiny"), arena_map)
        self.assertIsNone(arena_map_for_key("tin"))

    def test_uploaded_maps_have_no_key(self) -> None:
        first = services.upload_map("One", png_upload("one.png"))
        second = services.upload_map("Two", png_upload("two.png"))
        self.assertIsNone(first.map_key)
        self.assertIsNone(second.map_key)
        self.assertIsNone(arena_map_for_key(""))


def _parent(data: dict, path: tuple[str, ...]) -> dict:
    for step in path[:-1]:
        data = data[step]
    return data


def _set(*path: str, to: Any) -> Callable[[dict], None]:
    def edit(data: dict) -> None:
        _parent(data, path)[path[-1]] = to

    return edit


def _drop(*path: str) -> Callable[[dict], None]:
    def edit(data: dict) -> None:
        del _parent(data, path)[path[-1]]

    return edit


def _png_header(ihdr: bytes) -> bytes:
    """A PNG with this IHDR chunk and no image data."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        checksum = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", b"")


class TestValidation(ExportMixin, TestCase):
    """D4: each fault alone is refused, and the loaded map is left as it was."""

    def setUp(self) -> None:
        super().setUp()
        self.arena_map = self.load().arena_map
        self.before = self.state()

    def state(self) -> tuple:
        row = ArenaMap.objects.filter(map_key="tiny").values().get()
        files = sorted(p.name for p in (self.media_root / "maps").iterdir())
        return row, services.get_zone_config(self.arena_map), files

    def assert_refused(self, message: str, key: str = "tiny") -> None:
        with self.assertRaisesRegex(FpsMapError, message):
            self.load(key)
        self.assertEqual(ArenaMap.objects.count(), 1)
        self.assertEqual(self.state(), self.before)

    def assert_each_refused(
        self, cases: dict[str, tuple[str, Callable[[dict], Any]]]
    ) -> None:
        for name, (message, edit) in cases.items():
            with self.subTest(case=name):
                self.write(edit)
                self.assert_refused(message)

    def test_a_missing_field(self) -> None:
        cases: dict[str, tuple[str, Callable[[dict], Any]]] = {}
        for field in ("name", "img_width", "img_height", "feet_per_pixel"):
            cases[field] = (f"{field} must be", _drop(field))
        for field in EXPORT["world"]:
            cases[f"world {field}"] = (f"{field} must be", _drop("world", field))
        for field in EXPORT["zone_config"]:
            if field != "spawn_user_edited":
                cases[f"zone_config {field}"] = (
                    f"zone_config is missing {field}",
                    _drop("zone_config", field),
                )
        cases["world"] = ("world is missing", _drop("world"))
        cases["zone_config"] = ("zone_config is missing or", _drop("zone_config"))
        self.assert_each_refused(cases)

    def test_a_bad_value(self) -> None:
        nan = float("nan")
        self.assert_each_refused(
            {
                "blank name": ("name must be", _set("name", to=" ")),
                "long name": ("name must be", _set("name", to="x" * 101)),
                "name not text": ("name must be", _set("name", to=5)),
                "world not an object": ("world is missing", _set("world", to=[1])),
                "x0 not finite": ("x0 must be", _set("world", "x0", to=nan)),
                "x0 too big": ("x0 must be", _set("world", "x0", to=10**400)),
                "x0 a bool": ("x0 must be", _set("world", "x0", to=True)),
                "z0 not a number": ("z0 must be", _set("world", "z0", to="1")),
                "cell_m zero": ("cell_m must be", _set("world", "cell_m", to=0)),
                "cols not whole": ("cols must be", _set("world", "cols", to=5.5)),
                "scale zero": ("feet_per_pixel", _set("feet_per_pixel", to=0)),
                "scale not finite": ("feet_per_pixel", _set("feet_per_pixel", to=nan)),
            }
        )

    def test_a_zone_config_that_does_not_fit(self) -> None:
        def zones(to: list) -> Callable[[dict], None]:
            return _set("zone_config", "zones", to=to)

        self.assert_each_refused(
            {
                "bad zone value": ("not valid", zones([[9] * 5] * 4)),
                "no zones": ("rows and cols", zones([])),
                "a row short": ("rows and cols", zones([[1] * 5] * 3)),
                "a column short": ("rows and cols", zones([[1] * 4] * 4)),
                "zone_size": (
                    "cell_px differ",
                    _set("zone_config", "zone_size", to=10),
                ),
            }
        )

    def test_a_stated_size_that_is_not_the_images(self) -> None:
        self.assert_each_refused(
            {
                "width": ("stated size", _set("img_width", to=120)),
                "height": ("stated size", _set("img_height", to=100)),
            }
        )

    def test_a_bad_image(self) -> None:
        jpeg = io.BytesIO()
        PILImage.new("RGB", (100, 80), "white").save(jpeg, format="JPEG")
        huge = struct.pack(">IIBBBBB", 40000, 40000, 8, 2, 0, 0, 0)
        cases = {
            "not an image": ("readable PNG", b"nope"),
            "cut short": ("readable PNG", export_png()[:-40]),
            "not a PNG": ("readable PNG", jpeg.getvalue()),
            "short header": ("readable PNG", _png_header(b"\0" * 5)),
            "huge": ("readable PNG", _png_header(huge)),
            "wrong width": ("stated size", export_png(width=120)),
            "wrong height": ("stated size", export_png(height=100)),
        }
        for name, (message, png) in cases.items():
            with self.subTest(case=name):
                self.write(png=png)
                self.assert_refused(message)

    def test_an_image_that_does_not_fit_the_grid(self) -> None:
        # The JSON and the PNG agree with each other, not with the grid.
        self.write(_set("img_width", to=120), png=export_png(width=120))
        self.assert_refused("world block differ")
        self.write(_set("img_height", to=100), png=export_png(height=100))
        self.assert_refused("world block differ")

    def test_json_that_is_not_an_object(self) -> None:
        for text, message in (("{", "not valid JSON"), ("[]", "not an object")):
            with self.subTest(text=text):
                (self.folder / "tiny_lfsim.json").write_text(text, encoding="utf-8")
                self.assert_refused(message)

    def test_missing_files(self) -> None:
        self.assert_refused("other_lfsim.json", key="other")
        self.write(key="other")
        (self.folder / "other.png").unlink()
        self.assert_refused("other.png", key="other")

    def test_a_key_that_is_not_a_map_key(self) -> None:
        # "Tiny" opens the "tiny" files on Windows.
        for key in ("", "../tiny", "a b", "Tiny", "x" * 65):
            with self.subTest(key=key):
                self.assert_refused("map key", key=key)


class TestReload(ExportMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.arena_map = self.load().arena_map

    def add_sight_lines(self) -> None:
        for model, fields in SIGHT_LINE_ROWS:
            model.objects.create(arena_map=self.arena_map, zone_size=20, **fields)

    def sight_line_rows(self) -> list[int]:
        return [model.objects.count() for model, _fields in SIGHT_LINE_ROWS]

    def test_updates_the_same_row_and_keeps_its_rounds(self) -> None:
        game_round = GameRound.objects.create(round_number=1, arena_map=self.arena_map)
        self.write(_set("name", to="Renamed"))
        loaded = self.load()
        self.assertEqual(loaded.arena_map.pk, self.arena_map.pk)
        self.assertEqual((loaded.created, loaded.round_count), (False, 1))
        self.assertEqual(ArenaMap.objects.get().name, "Renamed")
        game_round.refresh_from_db()
        self.assertEqual(game_round.arena_map_id, self.arena_map.pk)

    def test_map_editor_changes_are_replaced(self) -> None:
        services.save_zone_config(
            self.arena_map,
            zone_size=20,
            zones=[[1] * 5] * 4,
            wall_meta={},
            elevation=[[2.0] * 5] * 4,
            red_spawn=[[0, 0]],
            blue_spawn=[[0, 1]],
            bases=[],
        )
        self.write(_set("zone_config", "red_spawn", to=None))
        self.load()
        config = services.get_zone_config(self.arena_map)
        self.assertIsNone(config["elevation"])
        self.assertEqual(config["red_spawn"], [])
        self.assertEqual(config["blue_spawn"], [[2, 3]])
        self.assertEqual(config["zones"], EXPORT["zone_config"]["zones"])
        self.assertEqual(len(config["bases"]), 2)

    def test_sight_lines_are_kept_when_nothing_changed(self) -> None:
        self.add_sight_lines()
        self.write(_set("zone_config", "red_spawn", to=[[1, 3]]))
        self.assertFalse(self.load().sight_lines_cleared)
        self.assertEqual(self.sight_line_rows(), [1, 1, 1, 1])

    def test_sight_lines_are_cleared_by_each_difference(self) -> None:
        open_grid = [[1] * 5] * 4
        bases = [{"type": "red", "x_px": 31, "y_px": 30}]
        cases: dict[str, Callable[[dict], Any]] = {
            "zones": _set("zone_config", "zones", to=open_grid),
            "wall details": _set("zone_config", "wall_meta", to={}),
            "elevation": _set("zone_config", "elevation", to=[[1.0] * 5] * 4),
            "bases": _set("zone_config", "bases", to=bases),
        }
        for name, edit in cases.items():
            with self.subTest(case=name):
                self.write()
                self.load()
                self.add_sight_lines()
                self.write(edit)
                self.assertTrue(self.load().sight_lines_cleared)
                self.assertEqual(self.sight_line_rows(), [0, 0, 0, 0])

    def test_sight_lines_are_cleared_by_a_new_zone_size(self) -> None:
        self.add_sight_lines()

        def edit(data: dict) -> None:
            data["zone_config"]["zone_size"] = data["world"]["cell_px"] = 10
            data["img_width"], data["img_height"] = 50, 40

        self.write(edit, png=export_png(50, 40))
        self.assertTrue(self.load().sight_lines_cleared)
        self.assertEqual(self.sight_line_rows(), [0, 0, 0, 0])

    def test_nothing_to_clear_is_reported_as_such(self) -> None:
        self.write(_set("zone_config", "wall_meta", to={}))
        self.assertFalse(self.load().sight_lines_cleared)


class TestImageFile(ExportMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.arena_map = self.load().arena_map
        self.path = Path(self.arena_map.image.path)

    def files(self) -> list[Path]:
        return list((self.media_root / "maps").glob("fps_*"))

    def test_an_unchanged_image_is_not_written_again(self) -> None:
        self.path.write_bytes(b"marker")
        self.load()
        self.assertEqual(self.files(), [self.path])
        self.assertEqual(self.path.read_bytes(), b"marker")

    def test_a_missing_file_is_restored(self) -> None:
        self.path.unlink()
        self.load()
        self.assertEqual(self.path.read_bytes(), export_png())

    def test_a_replaced_file_is_deleted_after_commit(self) -> None:
        self.write(png=export_png(wall="#000000"))
        arena_map = self.load().arena_map
        self.assertNotEqual(Path(arena_map.image.path), self.path)
        self.assertEqual(self.files(), [Path(arena_map.image.path)])

    def test_a_rolled_back_reload_keeps_the_old_file(self) -> None:
        self.write(png=export_png(wall="#000000"))
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                load_fps_map("tiny", self.folder)
                raise RuntimeError
        self.assertTrue(self.path.exists())
        self.arena_map.refresh_from_db()
        self.assertEqual(Path(self.arena_map.image.path), self.path)


class TestPicture(ExportMixin, TestCase):
    """D8: the processed-image endpoint, which the map editor, Playback and
    the heatmaps draw."""

    def processed(self, arena_map: ArenaMap) -> bytes:
        client = APIClient()
        client.force_authenticate(
            get_user_model().objects.create_user("a@example.com", "pw")
        )
        url = reverse("arenamap-processed-image", args=[arena_map.pk])
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        return b"".join(response.streaming_content)

    def test_a_keyed_map_shows_its_exported_image(self) -> None:
        self.assertEqual(self.processed(self.load().arena_map), export_png())

    def test_an_uploaded_map_still_shows_black_and_white(self) -> None:
        upload = png_upload()
        original = upload.read()
        upload.seek(0)
        body = self.processed(services.upload_map("Uploaded", upload))
        self.assertNotEqual(body, original)
        with PILImage.open(io.BytesIO(body)) as img:
            self.assertEqual(img.mode, "L")


class TestCommand(ExportMixin, TestCase):
    def run_command(self, *args: str) -> str:
        out = io.StringIO()
        call_command("load_fps_map", *args, stdout=out)
        return out.getvalue()

    def test_loads_a_committed_map_by_default(self) -> None:
        out = self.run_command("greybox")
        self.assertIn("Created", out)
        self.assertIn("68 rows x 101 columns", out)
        self.assertIsNotNone(arena_map_for_key("greybox"))

    def test_a_first_map_does_not_keep_the_default_maps_out(self) -> None:
        self.run_command("tiny", "--from", str(self.folder))
        services.ensure_default_maps()
        self.assertEqual(ArenaMap.objects.filter(is_default=True).count(), 2)

    def test_reload_from_a_folder_says_what_changed(self) -> None:
        arena_map = self.load().arena_map
        GameRound.objects.create(round_number=1, arena_map=arena_map)
        SightLineConfig.objects.create(
            arena_map=arena_map, zone_size=20, sight_data={"1,1": []}
        )
        self.write(_set("zone_config", "wall_meta", to={}))
        out = self.run_command("tiny", "--from", str(self.folder))
        self.assertIn("Updated", out)
        self.assertIn("Rounds on this map: 1", out)
        self.assertIn("Sight lines cleared", out)

    def test_an_unknown_key_is_a_command_error(self) -> None:
        with self.assertRaisesMessage(CommandError, "nowhere_lfsim.json"):
            self.run_command("nowhere")
        self.assertFalse(ArenaMap.objects.filter(map_key__isnull=False).exists())
