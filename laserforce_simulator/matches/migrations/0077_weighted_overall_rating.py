"""SM5-09: bring stored numbers onto the weighted Overall rating.

Ratings history rows carry their 19 stats, so their rating is worked out again. Potential
moves by as much as the rating did, and a salary (a fixed multiple of it) in proportion.
"""

from typing import Any

from django.db import migrations

#: ``matches.sim_helpers.skill.STAT_WEIGHTS`` on the day of this migration.
_WEIGHTS = {
    "player_awareness": 150,
    "game_awareness": 150,
    "resource_awareness": 150,
    "decision_making": 150,
    "positioning": 120,
    "stamina": 60,
    "speed": 60,
    "flexibility": 60,
    "adaptability": 120,
    "communication": 60,
    "teamwork": 60,
    "accuracy": 20,
    "survival": 20,
    "special_usage": 20,
}
#: The stats the old plain average also counted.
_UNWEIGHTED = (
    "Offensive_synergy",
    "defensive_synergy",
    "midfield_synergy",
    "resupply_synergy",
    "resupply_efficiency",
)
_BATCH = 500


def _old(row: Any) -> float:
    return sum(getattr(row, s) for s in (*_WEIGHTS, *_UNWEIGHTED)) / 19


def _new(row: Any) -> float:
    return sum(w * getattr(row, s) for s, w in _WEIGHTS.items()) / 1200


def _potential(row: Any, old: float, new: float) -> float:
    return min(100.0, max(new, row.potential + new - old))


def reweigh(apps: Any, schema_editor: Any) -> None:
    Rating = apps.get_model("matches", "PlayerSeasonRating")
    rows = []
    for row in Rating.objects.iterator(chunk_size=_BATCH):
        old, new = _old(row), _new(row)
        row.overall_rating = new
        if row.potential is not None:
            row.potential = _potential(row, old, new)
        rows.append(row)
    Rating.objects.bulk_update(rows, ["overall_rating", "potential"], batch_size=_BATCH)

    Player = apps.get_model("teams", "Player")
    players = []
    for player in Player.objects.exclude(potential=None, salary=None).iterator(
        chunk_size=_BATCH
    ):
        old, new = _old(player), _new(player)
        if player.potential is not None:
            player.potential = _potential(player, old, new)
        if player.salary is not None and old > 0:
            player.salary *= new / old
        players.append(player)
    Player.objects.bulk_update(players, ["potential", "salary"], batch_size=_BATCH)


class Migration(migrations.Migration):
    dependencies = [
        ("matches", "0076_match_file_import"),
        ("teams", "0016_imported_teams_and_players"),
    ]

    operations = [migrations.RunPython(reweigh, migrations.RunPython.noop)]
