"""Tests for the repo-level ``scripts/lfstats_import/`` LFstats -> roster CSV tools.

The scripts live outside the Django project, so they are loaded by path. Formulas
are documented in docs/lfstats-import.md; these tests pin the anchors (a player
exactly at the field average scores 50) rather than every constant.
"""

import importlib.util
import json
import tempfile
from pathlib import Path
from types import ModuleType
from unittest import TestCase
from unittest.mock import patch

from laserforce_simulator.testing import run_project_python
from teams.roster_importer import parse_roster_csv

_DIR = Path(__file__).resolve().parent.parent / "scripts" / "lfstats_import"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"lfstats_{name}", _DIR / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


compute = _load("compute")
extract = _load("extract")

_POSITIONS = ("commander", "heavy", "scout", "ammo", "medic")


def _baseline() -> dict:
    """Field averages; every position uses the same numbers for simplicity."""
    return {
        "avg_accuracy": 0.75,
        "avg_hit_diff": 1.0,
        "avg_times_hit": 40.0,
        "elimination_rate": 0.5,
        "avg_nukes_canceled": 0.02,
        "avg_mvp": 15.0,
        "win_rate": 0.5,
        "avg_penalties": 0.0,
        "avg_shots_hit": 50.0,
        "avg_uptime_pct": 0.6,
        "avg_medic_hits": 2.0,
        "avg_eliminations": 0.5,
        "avg_assists": 5.0,
        "avg_resupplies_given": 30.0,
        "avg_nukes_detonated": 3.0,
        "avg_missiles_hit": 4.0,
        "avg_rapid_fire": 2.0,
    }


def _row(position: str, games: int = 50, **overrides: float) -> dict:
    return {"position": position, "games": games, **_baseline(), **overrides}


def _player(ipl: str, prefs: list[str], home: str = "Home", games: int = 100) -> dict:
    return {"ipl": ipl, "name": ipl, "prefs": prefs, "home": home, "games_2y": games}


def _use_plain_accuracy(case: TestCase) -> None:
    """Read ``avg_accuracy`` as it is, so a test can set it (``TestEnemyAccuracy``
    covers taking the Resupplies and Base hits out)."""
    patcher = patch(
        "teams.lfstats_formulas.enemy_accuracy", lambda row: row["avg_accuracy"]
    )
    patcher.start()
    case.addCleanup(patcher.stop)


class TestLogPart(TestCase):
    def test_average_is_50_and_double_is_75(self) -> None:
        self.assertEqual(compute.log_part(10, 10, 0.25), 50)
        self.assertEqual(compute.log_part(20, 10, 0.25), 75)
        self.assertEqual(compute.log_part(5, 10, 0.25), 25)

    def test_floor_and_missing_data(self) -> None:
        self.assertEqual(compute.log_part(0, 1, 0.25), 0)  # 50 + 25*log2(0.25) = 0
        self.assertIsNone(compute.log_part(None, 10, 0.25))
        self.assertIsNone(compute.log_part(5, 0, 0.25))


class TestStatsFor(TestCase):
    def setUp(self) -> None:
        self.baselines = {p: _baseline() for p in _POSITIONS}
        _use_plain_accuracy(self)

    def test_player_at_field_average_scores_50(self) -> None:
        stats = compute.stats_for(
            [_row("scout")], [_row("scout")], self.baselines, self.baselines
        )
        self.assertEqual(set(stats), set(compute.STAT_COLUMNS))
        expected = {s: 50 for s in compute.STAT_COLUMNS}
        expected["accuracy"] = 75  # raw accuracy, not position-relative
        self.assertEqual(stats, expected)

    def test_double_mvp_raises_mvp_based_stats_to_75(self) -> None:
        stats = compute.stats_for(
            [_row("heavy", avg_mvp=30.0)], [], self.baselines, self.baselines
        )
        self.assertEqual(stats["game_awareness"], 75)
        self.assertEqual(stats["defensive_synergy"], 75)
        self.assertEqual(stats["midfield_synergy"], 75)
        self.assertEqual(stats["adaptability"], 50)  # no losses -> default

    def test_stats_are_games_weighted_across_positions(self) -> None:
        rows = [
            _row("scout", games=30, avg_mvp=30.0),
            _row("medic", games=10, avg_mvp=15.0),
        ]
        stats = compute.stats_for(rows, [], self.baselines, self.baselines)
        self.assertEqual(stats["game_awareness"], round((30 * 75 + 10 * 50) / 40))

    def test_values_clamp_to_0_100(self) -> None:
        stats = compute.stats_for(
            [_row("commander", avg_mvp=-5.0, avg_accuracy=2.0)],
            [],
            self.baselines,
            self.baselines,
        )
        self.assertEqual(stats["game_awareness"], 0)
        self.assertEqual(stats["accuracy"], 100)


class TestFormulasModule(TestCase):
    """LFS-01b: the formulas live in ``teams.lfstats_formulas``; compute.py uses them."""

    def test_compute_uses_the_formulas_module(self) -> None:
        from teams import lfstats_formulas

        for name in (
            "clamp",
            "log_part",
            "pos_avg",
            "mean",
            "stats_for",
            "preferred_roles",
            "STAT_COLUMNS",
            "SPECIAL",
            "SUPPORT",
            "COUNT_FLOOR",
            "MVP_FLOOR",
            "RATIO_FLOOR",
            "SECOND_ROLE_SHARE",
        ):
            self.assertIs(getattr(compute, name), getattr(lfstats_formulas, name))

    def test_default_constants_pin_the_calibrated_values(self) -> None:
        # LFS-01g: the Training search's pick (docs/lfstats-import.md
        # "Calibration results"). Only preferred_role_boost moved, from 1.2.
        # CAL-07 added mechanical_spread ("Skill rating").
        from teams.lfstats_formulas import DEFAULT_CONSTANTS, ImportConstants

        self.assertEqual(
            DEFAULT_CONSTANTS,
            ImportConstants(
                log_scale=25.0,
                accuracy_offset=0.0,
                accuracy_scale=100.0,
                survival_times_hit_weight=0.5,
                preferred_role_boost=1.0,
                mechanical_spread=0.25,
            ),
        )


class TestNoDjangoImportsLeaked(TestCase):
    """``teams.lfstats_formulas`` imports cleanly without pulling in Django."""

    def test_no_django_imports_leaked(self) -> None:
        script = (
            "import teams.lfstats_formulas; "
            "import sys; "
            "print(','.join(m for m in sys.modules if m.startswith('django')))"
        )
        proc = run_project_python(script)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout.strip(),
            "",
            f"django modules leaked into teams.lfstats_formulas: {proc.stdout!r}",
        )


class TestEnemyAccuracy(TestCase):
    """CAL-08: ``enemy_accuracy`` counts only the shots at enemies."""

    def test_enemy_accuracy_leaves_out_resupplies_and_base_hits(self) -> None:
        from teams.lfstats_formulas import BASE_HITS, enemy_accuracy

        # 80 of 100 shots hit: 30 Resupplies and the Role's Base hits, the rest Tags.
        row = _row("ammo", avg_accuracy=0.8, avg_shots_hit=80.0)
        tags = 80 - 30 - BASE_HITS["ammo"]
        self.assertAlmostEqual(enemy_accuracy(row) or 0.0, tags / (tags + 20))

    def test_enemy_accuracy_without_shot_data_is_the_plain_accuracy(self) -> None:
        from teams.lfstats_formulas import enemy_accuracy

        for hits, accuracy in ((0.0, 0.7), (50.0, 0.0)):
            row = _row("medic", avg_accuracy=accuracy, avg_shots_hit=hits)
            self.assertEqual(enemy_accuracy(row), accuracy)


class TestImportConstants(TestCase):
    """Each ``ImportConstants`` field moves its stat as the spec says."""

    def setUp(self) -> None:
        self.baselines = {p: _baseline() for p in _POSITIONS}
        _use_plain_accuracy(self)

    def _stats(self, row: dict, **constants: float) -> dict[str, int]:
        from teams.lfstats_formulas import ImportConstants

        return compute.stats_for(
            [row], [], self.baselines, self.baselines, ImportConstants(**constants)
        )

    def test_survival_is_50_for_an_average_player_of_any_position(self) -> None:
        for rate in (0.2, 0.7):
            baselines = {"medic": _baseline() | {"elimination_rate": rate}}
            row = _row("medic", elimination_rate=rate)
            stats = compute.stats_for([row], [], baselines, baselines)
            self.assertEqual(stats["survival"], 50)

    def test_accuracy_offset_lowers_accuracy(self) -> None:
        self.assertEqual(self._stats(_row("scout"))["accuracy"], 75)
        self.assertEqual(
            self._stats(_row("scout"), accuracy_offset=-20)["accuracy"], 55
        )

    def test_accuracy_scale_multiplies_raw_accuracy(self) -> None:
        self.assertEqual(self._stats(_row("scout"), accuracy_scale=80)["accuracy"], 60)

    def test_log_scale_doubles_a_ratio_stats_distance_from_50(self) -> None:
        # MVP at 2**0.4 times the field: 50 + 25 * 0.4 = 60 by default.
        row = _row("heavy", avg_mvp=15.0 * 2**0.4, avg_assists=5.0 * 2**-0.4)
        default, doubled = self._stats(row), self._stats(row, log_scale=50.0)
        self.assertEqual(
            (default["game_awareness"], doubled["game_awareness"]), (60, 70)
        )
        self.assertEqual((default["communication"], doubled["communication"]), (40, 30))

    def test_survival_times_hit_weight_1_ignores_elimination_rate(self) -> None:
        row = _row("scout", elimination_rate=1.0)
        whole = {"mechanical_spread": 1.0}
        self.assertEqual(self._stats(row, **whole)["survival"], 25)  # mean(50, 0)
        self.assertEqual(
            self._stats(row, survival_times_hit_weight=1.0, **whole)["survival"], 50
        )

    def test_mechanical_spread_keeps_a_share_of_the_distance_from_average(self) -> None:
        # Accuracy 95% against a 75% field; survival 25 against a 50 field.
        row = _row("scout", avg_accuracy=0.95, elimination_rate=1.0)
        for share, accuracy, survival in ((1.0, 95, 25), (0.4, 83, 40), (0.0, 75, 50)):
            stats = self._stats(row, mechanical_spread=share)
            self.assertEqual(
                (stats["accuracy"], stats["survival"]), (accuracy, survival)
            )

    def test_mechanical_spread_leaves_the_other_stats_alone(self) -> None:
        row = _row("scout", avg_accuracy=0.95, avg_mvp=25.0, avg_times_hit=20.0)
        kept, pulled = (self._stats(row, mechanical_spread=s) for s in (1.0, 0.0))
        for stat in set(kept) - {"accuracy", "survival"}:
            self.assertEqual(kept[stat], pulled[stat], stat)

    def test_one_position_row_gives_that_positions_stats(self) -> None:
        from teams.lfstats_formulas import ImportConstants

        scout = _row("scout", games=30, avg_mvp=30.0, avg_accuracy=0.9)
        medic = _row("medic", games=10, avg_mvp=15.0, avg_accuracy=0.5)
        both, only_scout, only_medic = (
            compute.stats_for(
                rows,
                [],
                self.baselines,
                self.baselines,
                ImportConstants(mechanical_spread=1.0),
            )
            for rows in ([scout, medic], [scout], [medic])
        )
        self.assertEqual(
            (only_scout["game_awareness"], only_scout["accuracy"]), (75, 90)
        )
        self.assertEqual(
            (only_medic["game_awareness"], only_medic["accuracy"]), (50, 50)
        )
        self.assertEqual((both["game_awareness"], both["accuracy"]), (69, 80))


class TestMinGames(TestCase):
    def test_player_needs_26_games_in_total(self) -> None:
        self.assertEqual(compute.MIN_GAMES, 26)
        baselines = {p: _baseline() for p in _POSITIONS}
        rows: dict = {}
        for ipl, split in (("#25", (15, 10)), ("#26", (16, 10))):
            for role, games in zip(("scout", "medic"), split):
                rows[f"{ipl}|{role}"] = {
                    **_row(role, games=games),
                    "ipl_id": ipl,
                    "callsign": ipl,
                }
        data = {
            "rows": {"all": rows, "loss": {}},
            "baselines": {"all": baselines, "loss": baselines},
            "alltime": {},
            "homes": {},
        }
        self.assertEqual([p["ipl"] for p in compute.build_players(data)], ["#26"])


class TestPreferredRoles(TestCase):
    def test_second_role_needs_20_percent_of_games(self) -> None:
        rows = [_row("scout", games=80), _row("medic", games=20)]
        self.assertEqual(compute.preferred_roles(rows), ["scout", "medic"])
        rows = [_row("scout", games=81), _row("medic", games=19)]
        self.assertEqual(compute.preferred_roles(rows), ["scout"])


class TestAssignTeams(TestCase):
    def _six(self, home: str = "Home") -> list[dict]:
        roles = ["commander", "heavy", "scout", "scout", "medic", "ammo"]
        return [_player(f"{home}{i}", [r], home) for i, r in enumerate(roles)]

    def test_one_full_roster_and_extra_goes_to_free_agents(self) -> None:
        players = [*self._six(), _player("Extra", ["heavy"], games=1)]
        compute.assign_teams(players)
        teams = {p["ipl"]: p["team"] for p in players}
        self.assertEqual(teams["Extra"], compute.FREE_AGENTS_TEAM_NAME)
        self.assertEqual({t for k, t in teams.items() if k != "Extra"}, {"Home 1"})

    def test_second_preferred_role_fills_a_gap(self) -> None:
        players = self._six()
        players[0] = _player("Flex", ["scout", "commander"])  # no pure commander
        players.append(_player("Sc3", ["scout"], games=1))
        compute.assign_teams(players)
        flex = next(p for p in players if p["ipl"] == "Flex")
        self.assertEqual((flex["team"], flex["role"]), ("Home 1", "commander"))

    def test_single_role_scout_fills_any_open_slot(self) -> None:
        players = self._six()
        players[4] = _player("Sc3", ["scout"])  # replaces the medic
        compute.assign_teams(players)
        self.assertEqual({p["team"] for p in players}, {"Home 1"})
        self.assertEqual(
            sorted(p["role"] for p in players),
            ["ammo", "commander", "heavy", "medic", "scout", "scout"],
        )

    def test_repeated_name_on_a_team_gets_ipl_suffix(self) -> None:
        a, b = _player("#A", ["heavy"], games=9), _player("#B", ["heavy"], games=1)
        a["name"] = b["name"] = "Twin"
        compute.assign_teams([a, b])
        self.assertEqual(a["csv_name"], "Twin")
        self.assertEqual(b["csv_name"], "Twin (#B)")


class TestCsvRoundTrip(TestCase):
    def test_output_parses_with_the_roster_importer(self) -> None:
        baselines = {p: _baseline() for p in _POSITIONS}
        rows: dict = {}
        roles = ["commander", "heavy", "scout", "scout", "medic", "ammo", "scout"]
        for i, role in enumerate(roles):
            rows[f"#{i}|{role}"] = {
                **_row(role, games=60 - i),
                "ipl_id": f"#{i}",
                "callsign": f"P{i}",
            }
        data = {
            "rows": {"all": rows, "loss": {}},
            "baselines": {"all": baselines, "loss": baselines},
            "alltime": {"#0": 900},
            "homes": {f"#{i}": "Loveland" for i in range(7)},
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.csv"
            compute.write_csv(compute.build_players(data), str(out))
            parsed = parse_roster_csv(out.read_text(encoding="utf-8"))
        self.assertEqual(len(parsed.by_team["Loveland 1"]), 6)
        self.assertEqual([r.name for r in parsed.by_team["Free Agents"]], ["P6"])
        commander = next(r for r in parsed.rows if r.name == "P0")
        self.assertEqual(commander.profile["total_games"], 900)
        self.assertEqual(commander.profile["home_site"], "Loveland")


class TestExtract(TestCase):
    def _write(self, path: Path, records: list[dict]) -> None:
        path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")

    def _call(self, tool_id: str, name: str, inp: dict, result: dict) -> list[dict]:
        use = {
            "type": "tool_use",
            "id": tool_id,
            "name": f"mcp__x__{name}",
            "input": inp,
        }
        res = {
            "type": "tool_result",
            "tool_use_id": tool_id,
            "content": [{"type": "text", "text": json.dumps(result)}],
        }
        return [{"message": {"content": [use]}}, {"message": {"content": [res]}}]

    def test_collects_rows_baselines_and_homes_once(self) -> None:
        board = {
            "group_by_position": True,
            "qualify": {"min_games": 26},
            "scope": {"team_result": "loss"},
        }
        row = {"ipl_id": "#A", "position": "scout", "games": 3, "avg_mvp": 9.0}
        resolve = {
            "data": {
                "players": [
                    {
                        "status": "unique",
                        "matches": [
                            {"ipl_id": "#A", "home_center": {"name": "Syracuse"}}
                        ],
                    }
                ]
            }
        }
        stats = {
            "data": {
                "baseline": {"breakdown": [{"position": "scout", "avg_mvp": 12.0}]}
            }
        }
        records = [
            *self._call("t1", "lfstats_leaderboard", board, {"data": [row]}),
            *self._call("t2", "lfstats_resolve", {"players": ["#A"]}, resolve),
            *self._call(
                "t3", "lfstats_player_stats", {"breakdown": ["position"]}, stats
            ),
            {"not json": True},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.jsonl"
            self._write(path, records)
            snapshot = extract.collect([str(path), str(path)])
        self.assertEqual(snapshot["rows"]["loss"], {"#A|scout": row})
        self.assertEqual(snapshot["rows"]["all"], {})
        self.assertEqual(snapshot["homes"], {"#A": "Syracuse"})
        self.assertEqual(snapshot["baselines"]["all"]["scout"]["avg_mvp"], 12.0)
