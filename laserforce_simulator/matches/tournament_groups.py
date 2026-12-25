"""LG-02x-2 — Trios / Duos Tournaments: lock, per-Round roles, table, champion.

The ORM side of ``matches.group_play``. ``Tournament.lock_and_build`` and
``tournament_engine`` call in here for the two ``group_size`` formats.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction

from teams.models import Player, Team

from .group_play import (
    MAX_GROUPS,
    SideRoles,
    even_match_count,
    group_schedule,
    groups_per_match,
    role_plan,
)
from .models import BracketNode, PlayerRoundState, Tournament, TournamentSubGroup
from .standings import match_score

_NOUNS = {"trios": "trio", "duos": "duo"}
_TEAM_NAME_MAX = 100


def group_noun(tournament: Tournament) -> str:
    return _NOUNS[tournament.format]


@dataclass
class GroupPlayerRow:
    """One Player's totals over the Tournament's played Rounds."""

    player: Player
    rounds: int = 0
    points: int = 0
    mvp: float = 0.0


@dataclass
class SubGroupRow:
    """One line of the Trios / Duos table. ``points`` sums the 6-point Match
    score; ``total_score`` counts only the Sub-group's own Players."""

    sub_group: TournamentSubGroup
    rank: int = 0
    matches_played: int = 0
    wins: int = 0
    losses: int = 0
    points: int = 0
    round_wins: int = 0
    total_score: int = 0
    mvp: float = 0.0
    players: list[GroupPlayerRow] = field(default_factory=list)


def _groups(tournament: Tournament) -> list[TournamentSubGroup]:
    return list(tournament.sub_groups.prefetch_related("entries__player__team"))


def group_players(sub_group: TournamentSubGroup) -> list[Player]:
    """The Sub-group's Players by id, off prefetched entries."""
    entries = sorted(sub_group.entries.all(), key=lambda e: e.player_id)
    return [entry.player for entry in entries]


def _members(groups: list[TournamentSubGroup]) -> dict[int, tuple[int, ...]]:
    return {g.id: tuple(p.id for p in group_players(g)) for g in groups}


def _set_slots(team: Team, slots: dict[str, int]) -> None:
    for slot, player_id in slots.items():
        setattr(team, f"slot_{slot}_id", player_id)


def _side_name(names: list[str]) -> str:
    """ "A & B", each name cut to its share when they do not fit together."""
    joined = " & ".join(names)
    if len(joined) <= _TEAM_NAME_MAX:
        return joined
    share = (_TEAM_NAME_MAX - 3 * (len(names) - 1)) // len(names)
    return " & ".join(name[:share].rstrip() for name in names)


def _check_groups(tournament: Tournament, groups: list[TournamentSubGroup]) -> None:
    size, noun = tournament.group_size, group_noun(tournament)
    fewest = groups_per_match(size)
    if not fewest <= len(groups) <= MAX_GROUPS:
        raise ValidationError(
            f"A {tournament.get_format_display()} tournament needs {fewest} to "
            f"{MAX_GROUPS} {noun}s. It has {len(groups)}."
        )
    loose = tournament.player_entries.filter(sub_group__isnull=True).count()
    if loose:
        raise ValidationError(f"{loose} pool players are not in a {noun} yet.")
    for group in groups:
        if len(group_players(group)) != size:
            raise ValidationError(f"{group.name} does not have {size} players.")


@transaction.atomic
def build_group_play(tournament: Tournament) -> None:
    """setup -> active: the whole rotating-partner schedule as ``group_play``
    nodes, one per Match, each side a marked draw Team of its Sub-groups."""
    groups = _groups(tournament)
    _check_groups(tournament, groups)
    size = tournament.group_size
    by_id = {g.id: g for g in groups}
    each = even_match_count(len(groups), size, tournament.group_matches)
    fixtures = group_schedule(list(by_id), size, each)
    # A side's order decides who takes which role first, so the side Team stores
    # one order: the Sub-groups by id.
    sides = [
        (tuple(sorted(f.side_a)), tuple(sorted(f.side_b)), f.round_number)
        for f in fixtures
    ]
    plan = role_plan([(a, b) for a, b, _ in sides], _members(groups))

    teams: dict[tuple[int, ...], Team] = {}

    def side_team(side: tuple[int, ...], roles: SideRoles) -> Team:
        if side not in teams:
            team = Team(
                name=_side_name([by_id[g].name for g in side]),
                is_draw_team=True,
                manager=tournament.manager,
            )
            _set_slots(team, roles.round1)
            team.save()
            for group_id in side:
                by_id[group_id].side_teams.add(team)
            teams[side] = team
        return teams[side]

    position: dict[int, int] = defaultdict(int)
    for (side_a, side_b, round_number), (roles_a, roles_b) in zip(sides, plan):
        BracketNode.objects.create(
            tournament=tournament,
            bracket_type="group_play",
            bracket_round=round_number,
            position=position[round_number],
            team_a=side_team(side_a, roles_a),
            team_b=side_team(side_b, roles_b),
            # Only ``break_tie`` reads these: sides have no Seeding.
            seed_a=1,
            seed_b=2,
        )
        position[round_number] += 1
    tournament.group_matches = each
    tournament.state = "active"
    tournament.save(update_fields=["group_matches", "state"])


def _sides(
    tournament: Tournament, groups: list[TournamentSubGroup]
) -> dict[int, tuple[int, ...]]:
    """``{side Team id: its Sub-group ids}``."""
    by_team: dict[int, list[int]] = defaultdict(list)
    links = TournamentSubGroup.side_teams.through.objects.filter(
        tournamentsubgroup__in=groups
    ).values_list("team_id", "tournamentsubgroup_id")
    for team_id, group_id in links:
        by_team[team_id].append(group_id)
    return {team_id: tuple(sorted(ids)) for team_id, ids in by_team.items()}


def build_group_role_hook(node: BracketNode) -> Callable[[int, Team, Team], None]:
    """The ``before_round_hook`` that puts each side's Players in the slots the
    role plan gives them for that Round, in memory only.

    The plan is a pure function of the locked schedule, so it is worked out
    again here rather than stored.
    """
    tournament = node.tournament
    groups = _groups(tournament)
    sides = _sides(tournament, groups)
    nodes = list(
        tournament.nodes.filter(bracket_type="group_play")
        .order_by("bracket_round", "position")
        .values_list("id", "team_a_id", "team_b_id")
    )
    plan = role_plan([(sides[a], sides[b]) for _, a, b in nodes], _members(groups))
    roles_a, roles_b = plan[[node_id for node_id, _, _ in nodes].index(node.id)]
    roles = {node.team_a_id: roles_a, node.team_b_id: roles_b}

    def hook(round_number: int, team_red: Team, team_blue: Team) -> None:
        for team in (team_red, team_blue):
            side = roles[team.id]
            _set_slots(team, side.round1 if round_number == 1 else side.round2)

    return hook


def sub_group_standings(tournament: Tournament) -> list[SubGroupRow]:
    """The Trios / Duos table, best first; every Sub-group has a row.

    Order, as LFstats ranks the real events: Match points (2 per Round won, 2
    per Match won), Match wins, then the Sub-group's own score, then name.
    """
    groups = _groups(tournament)
    rows = {
        g.id: SubGroupRow(g, players=[GroupPlayerRow(p) for p in group_players(g)])
        for g in groups
    }
    player_rows = {p.player.id: (row, p) for row in rows.values() for p in row.players}
    sides = _sides(tournament, groups)

    nodes = tournament.nodes.filter(
        bracket_type="group_play", winner__isnull=False
    ).prefetch_related("series_matches__match")
    match_ids = []
    for node in nodes:
        match = next((sm.match for sm in node.series_matches.all() if sm.match), None)
        if match is None:
            continue
        match_ids.append(match.id)
        # ``node.winner`` also settles a Match tied on points.
        red, blue = match_score(
            match.red_rounds_won,
            match.blue_rounds_won,
            node.winner_id,
            match.team_red_id,
            match.team_blue_id,
        )
        for team_id, points, rounds_won in (
            (match.team_red_id, red, match.red_rounds_won),
            (match.team_blue_id, blue, match.blue_rounds_won),
        ):
            for group_id in sides.get(team_id, ()):
                row = rows[group_id]
                row.matches_played += 1
                row.wins += node.winner_id == team_id
                row.losses += node.winner_id != team_id
                row.points += points
                row.round_wins += rounds_won

    states = PlayerRoundState.objects.filter(
        game_round__match_id__in=match_ids, player_id__in=player_rows
    ).select_related("game_round")
    for state in states:
        row, player_row = player_rows[state.player_id]
        player_row.rounds += 1
        player_row.points += state.points_scored
        player_row.mvp += state.get_mvp
        row.total_score += state.points_scored
        row.mvp += state.get_mvp

    ranked = sorted(
        rows.values(),
        key=lambda r: (-r.points, -r.wins, -r.total_score, r.sub_group.name),
    )
    for rank, row in enumerate(ranked, start=1):
        row.rank = rank
    return ranked


@transaction.atomic
def complete_group_play_if_finished(tournament: Tournament) -> None:
    """Crown the table leader once every ``group_play`` node has a winner."""
    if tournament.state != "active" or not tournament.group_size:
        return
    if tournament.nodes.filter(winner__isnull=True).exists():
        return
    tournament.champion_sub_group = sub_group_standings(tournament)[0].sub_group
    tournament.state = "completed"
    tournament.save(update_fields=["champion_sub_group", "state"])
