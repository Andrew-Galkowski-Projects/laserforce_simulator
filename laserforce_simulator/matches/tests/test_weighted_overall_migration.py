"""SM5-09: migration 0077 brings stored ratings, potential and salaries onto the
weighted Overall rating."""

from __future__ import annotations

from importlib import import_module

import pytest
from django.apps import apps

from matches.development import STAT_FIELDS
from matches.finance import salary_for_overall
from matches.models import League, PlayerSeasonRating, Season
from matches.sim_helpers.skill import STAT_WEIGHTS
from teams.models import Player, Team

MIGRATION = import_module("matches.migrations.0077_weighted_overall_rating")
#: Positioning 90, the rest 50: a plain mean of 52.1, a weighted rating of 54.
STATS = dict.fromkeys(STAT_FIELDS, 50) | {"positioning": 90}
OLD, NEW = sum(STATS.values()) / 19, 54.0


def _player(name: str, **fields: object) -> Player:
    team, _ = Team.objects.get_or_create(name="Old numbers")
    return Player.objects.create(team=team, name=name, **STATS, **fields)


def test_the_frozen_weights_are_todays() -> None:
    assert MIGRATION._WEIGHTS == STAT_WEIGHTS
    assert {*MIGRATION._WEIGHTS, *MIGRATION._UNWEIGHTED} == set(STAT_FIELDS)


@pytest.mark.django_db
def test_stored_numbers_move_with_the_rating() -> None:
    star = _player("Star", potential=OLD + 10, salary=salary_for_overall(OLD))
    capped = _player("Capped", potential=99.0)
    plain = _player("Plain")
    season = Season.objects.create(
        league=League.objects.create(name="L"), name="S", start_date="2026-01-01"
    )
    row = PlayerSeasonRating.objects.create(
        player=star, season=season, overall_rating=OLD, potential=OLD + 10, **STATS
    )
    MIGRATION.reweigh(apps, None)
    for obj in (star, capped, plain, row):
        obj.refresh_from_db()
    assert star.potential == pytest.approx(NEW + 10)
    assert star.salary == pytest.approx(salary_for_overall(NEW))
    assert capped.potential == 100.0
    assert (plain.potential, plain.salary) == (None, None)
    assert row.overall_rating == pytest.approx(NEW)
    assert row.potential == pytest.approx(NEW + 10)
