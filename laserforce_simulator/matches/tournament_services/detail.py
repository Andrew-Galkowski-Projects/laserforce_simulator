"""ANG-01f — Tournament detail builders.

The bracket rounds, Series games, round-robin crosstable, stage and RR->DE cut
labels behind the Tournament detail API, moved out of the view layer
(ANG-01f-1) so the League playoffs screen and the API build them from one
place. This module imports no view module.
"""

from dataclasses import asdict

from django.db.models import QuerySet
from rest_framework.fields import DateTimeField

from teams.models import Team

from matches.api_refs import player_ref, season_ref, team_ref
from matches.models import (
    BracketNode,
    League,
    Match,
    Season,
    Tournament,
    TournamentPlayerEntry,
    TournamentSubGroup,
    count_series_wins,
)
from matches.standings import match_score
from matches.tournament_groups import SubGroupRow, sub_group_standings

# The three elimination sub-brackets the detail tree always renders, in order.
_ELIM_BRACKET_TYPES: tuple[str, ...] = ("winners", "losers", "grand_final")

# A pair meets at most four times: three round robins and a Split pool.
_LEG_KEYS: tuple[str, ...] = ("leg1", "leg2", "leg3", "leg4")

# ANG-01f — the derived name of a Player-pool draw played as RR->DE.
_RANDOM_DRAW_LABEL = "Random Draw"


def format_label(tournament: Tournament) -> str:
    """The Tournament's display format: "Random Draw" for a Player-pool draw
    played as RR->DE, otherwise the format's choice label."""
    if (
        tournament.team_assembly == "player_pool"
        and tournament.format == "round_robin_double_elim"
    ):
        return _RANDOM_DRAW_LABEL
    return tournament.get_format_display()


def is_embedded(tournament: Tournament) -> bool:
    """True for an in-League Tournament: referenced by any ``SeasonPhase``
    (the Season-wide bracket) or carrying a ``season_phase`` (regional /
    Worlds). A sandbox Tournament is neither."""
    if tournament.season_phase_id is not None:
        return True
    return tournament.season_phases.exists()


def _series_games(node: BracketNode, series_matches: list) -> list:
    """Per-Match scores for a node's played Series Matches, in node-slot order.

    Each entry is ``{game_number, match_id, score_a, score_b}`` where
    ``score_a`` / ``score_b`` are the 6-point :func:`match_score` from the
    perspective of the node's ``team_a`` / ``team_b`` slots (mapped through the
    Match's physical sides — ``team_a`` plays red in a tournament Match). Skips
    SeriesMatch rows with no played ``match``. Empty list for an unplayed node.
    """
    games = []
    for sm in series_matches:
        match = sm.match
        if match is None:
            continue
        red_score, blue_score = match_score(
            match.red_rounds_won,
            match.blue_rounds_won,
            match.winner_id,
            match.team_red_id,
            match.team_blue_id,
        )
        if match.team_red_id == node.team_a_id:
            score_a, score_b = red_score, blue_score
        else:
            score_a, score_b = blue_score, red_score
        games.append(
            {
                "game_number": sm.game_number,
                "match_id": match.id,
                "score_a": score_a,
                "score_b": score_b,
            }
        )
    return games


def node_view(node: BracketNode) -> dict:
    """The node-card view dict shared by the elimination tree, RR and Swiss
    sections (one shape, so the ``_tournament_round.html`` include is reused).
    """
    # LG-02b — Series win counts per slot, derived from SeriesMatch rows.
    series_matches = list(node.series_matches.all())
    wins_a, wins_b = count_series_wins(series_matches, node.team_a_id, node.team_b_id)
    return {
        "bracket_round": node.bracket_round,
        "position": node.position,
        "bracket_type": node.bracket_type,
        "team_a": node.team_a,
        "team_b": node.team_b,
        "seed_a": node.seed_a,
        "seed_b": node.seed_b,
        "is_bye": node.is_bye,
        "wins_a": wins_a,
        "wins_b": wins_b,
        "series_length": node.series_length,
        "series_matches": series_matches,
        "games": _series_games(node, series_matches),
        "winner": node.winner,
    }


def _rounds_by_type(nodes) -> dict[str, list]:
    """Group node view dicts by ``bracket_type`` then ``bracket_round``.

    Returns ``{bracket_type: [{bracket_round, nodes}, ...]}`` with each slice
    ordered by round; the three elimination keys are always present.
    """
    by_section: dict[str, dict[int, list]] = {bt: {} for bt in _ELIM_BRACKET_TYPES}
    for node in nodes:
        section = by_section.setdefault(node.bracket_type, {})
        section.setdefault(node.bracket_round, []).append(node_view(node))
    return {
        bt: [{"bracket_round": r, "nodes": rounds[r]} for r in sorted(rounds)]
        for bt, rounds in by_section.items()
    }


def _ordered_nodes(tournament: Tournament):
    """The Tournament's nodes with the relations every node card reads."""
    return (
        tournament.nodes.select_related("team_a", "team_b", "winner")
        .prefetch_related("series_matches__match")
        .order_by("bracket_round", "position")
    )


def build_rounds(tournament: Tournament, bracket_type: str) -> list:
    """One sub-bracket's rounds for the tree render: a list of
    ``{bracket_round, nodes}`` ordered by round, each node the node-card view
    dict. An empty list when the Tournament has no node of ``bracket_type``.
    """
    nodes = _ordered_nodes(tournament).filter(bracket_type=bracket_type)
    return _rounds_by_type(nodes).get(bracket_type, [])


def _build_all_rounds(tournament: Tournament) -> dict:
    """Every sub-bracket's rounds in one query: ``{"winners": [...], "losers":
    [...], "grand_final": [...], ...}``.

    For a single-elim Tournament ``"losers"`` and ``"grand_final"`` are empty
    lists and ``"winners"`` carries the whole tree (so the WB section renders
    exactly the old bracket).
    """
    return _rounds_by_type(list(_ordered_nodes(tournament)))


def _build_rr_crosstable(tournament: Tournament, rows: list) -> list:
    """LG-02c — N x N round-robin crosstable in Standings order.

    ``rows`` is the already-computed ``round_robin_standings()`` output (passed
    in by the caller so it is computed once and shared with the standings table).

    A pair's Matches are its legs in playing order (``bracket_round``, then
    ``position``), a **Split pool** Match being the last one.

    Cell-mapping rule: legs 1 and 3 -> cell[team_a][team_b]; legs 2 and 4 ->
    cell[team_b][team_a]; diagonal blank. An odd last leg has no partner on the
    other side of the diagonal, so it shows in both cells.

    Returns ``list[{"team": Team, "cells": [<cell | None>, ...]}]`` — one row
    per team in Standings order, each ``cells`` the N-long row of per-opponent
    cells in the same team order. A ``<cell>`` is ``None`` (diagonal) or a dict
    ``{"opponent_team_id", "leg1", "leg2", "leg3", "leg4"}`` where a leg is
    ``None`` or ``{"node_id", "team_score", "opp_score", "match_team",
    "match_opp", "played", "match_id"}`` from the row team's perspective —
    ``team_score`` / ``opp_score`` are total points, ``match_team`` /
    ``match_opp`` the 6-point Match score.
    """
    participants = list(tournament.participants.select_related("team"))
    team_by_id = {p.team_id: p.team for p in participants}
    team_ids = [p.team_id for p in participants]

    # A crosstable needs at least 2 teams. A player_pool Tournament sits in
    # `setup` with NO participants until the draw runs, so the detail page is
    # rendered (pool stage) before any team exists — short-circuit to an empty
    # crosstable.
    if len(team_ids) < 2:
        return []

    # Order teams by Standings rank (rows already ranked); fall back to any
    # enrolled team not yet ranked (defensive — compute_standings returns all).
    ordered_team_ids = [r.team_id for r in rows]
    for tid in team_ids:
        if tid not in ordered_team_ids:
            ordered_team_ids.append(tid)
    order_index = {tid: i for i, tid in enumerate(ordered_team_ids)}
    n = len(ordered_team_ids)

    nodes = list(
        tournament.nodes.filter(bracket_type="round_robin")
        .select_related("team_a", "team_b")
        # ANG-06-13b-3: ``_leg_dict`` reads ``series[0].match``; prefetching
        # it keeps the crosstable's query count flat in the field size.
        .prefetch_related("series_matches__match")
        .order_by("bracket_round", "position")
    )

    # cell[row_index][col_index] -> {"opponent_team_id", "leg1".."leg4"} | None
    grid: list[list] = [[None] * n for _ in range(n)]

    def _leg_dict(node, row_is_team_a: bool):
        series = list(node.series_matches.all())
        played = bool(node.winner_id is not None and series and series[0].match)
        team_score = None
        opp_score = None
        match_team = None  # 6-point Match score (this leg), row-team perspective
        match_opp = None
        match_id = None
        if played:
            match = series[0].match
            match_id = match.id
            red_match, blue_match = match_score(
                match.red_rounds_won,
                match.blue_rounds_won,
                match.winner_id,
                match.team_red_id,
                match.team_blue_id,
            )
            # Read from the persisted Match to be side-faithful: map node.team_a
            # / team_b to physical points by which physical side each held.
            if match.team_red_id == node.team_a_id:
                a_points, b_points = match.red_total_points, match.blue_total_points
                a_match, b_match = red_match, blue_match
            else:
                a_points, b_points = match.blue_total_points, match.red_total_points
                a_match, b_match = blue_match, red_match
            if row_is_team_a:
                team_score, opp_score = a_points, b_points
                match_team, match_opp = a_match, b_match
            else:
                team_score, opp_score = b_points, a_points
                match_team, match_opp = b_match, a_match
        return {
            "node_id": node.id,
            "team_score": team_score,
            "opp_score": opp_score,
            "match_team": match_team,
            "match_opp": match_opp,
            "played": played,
            "match_id": match_id,
        }

    def _place(node: BracketNode, leg: int, row_id: int, col_id: int) -> None:
        ri, ci = order_index[row_id], order_index[col_id]
        if grid[ri][ci] is None:
            grid[ri][ci] = {"opponent_team_id": col_id, **dict.fromkeys(_LEG_KEYS)}
        grid[ri][ci][f"leg{leg}"] = _leg_dict(node, row_id == node.team_a_id)

    nodes_by_pair: dict[tuple[int, int], list[BracketNode]] = {}
    for node in nodes:
        a_id, b_id = node.team_a_id, node.team_b_id
        if a_id not in order_index or b_id not in order_index:
            continue
        nodes_by_pair.setdefault((min(a_id, b_id), max(a_id, b_id)), []).append(node)

    for (low_id, high_id), pair_nodes in nodes_by_pair.items():
        for leg, node in enumerate(pair_nodes, start=1):
            unpaired = leg % 2 == 1 and leg == len(pair_nodes)
            if leg % 2 == 1:
                _place(node, leg, low_id, high_id)
            if leg % 2 == 0 or unpaired:
                _place(node, leg, high_id, low_id)

    crosstable = []
    for ri, row_id in enumerate(ordered_team_ids):
        crosstable.append({"team": team_by_id.get(row_id), "cells": grid[ri]})
    return crosstable


def _tournament_stage(tournament: Tournament, has_finals: bool) -> str:
    """LG-02c (RR->DE) — derive the display stage (NOT stored).

    - ``"setup"`` when state == setup.
    - ``"seeding"`` when RRDE, active, and no finals nodes exist yet.
    - ``"finals"`` when RRDE and the finals nodes exist.
    - ``"completed"`` when state == completed.

    For non-RRDE formats the badge does not render meaningfully; we return a
    benign value (the format name) so the key is always present.
    """
    if tournament.state == "setup":
        return "setup"
    if tournament.state == "completed":
        return "completed"
    if tournament.format == "round_robin_double_elim":
        return "finals" if has_finals else "seeding"
    if tournament.format == "swiss":
        return "swiss"
    return tournament.format


def _rrde_cut_labels(tournament: Tournament, rr_rows: list) -> dict:
    """LG-02c (RR->DE) — team_id -> "wb" | "lb" | "out" cut markers, built from
    ``round_robin_standings()`` rank order.

    Top ``wb_advancers`` rows -> "wb", next ``lb_advancers`` -> "lb", the rest
    -> "out". Computed only in the RRDE seeding stage (caller passes ``[]``
    otherwise so the result is empty).
    """
    labels: dict[int, str] = {}
    wb = tournament.wb_advancers
    lb = tournament.lb_advancers
    for i, row in enumerate(rr_rows):
        if i < wb:
            labels[row.team_id] = "wb"
        elif i < wb + lb:
            labels[row.team_id] = "lb"
        else:
            labels[row.team_id] = "out"
    return labels


def _can_play(tournament: Tournament, next_node: BracketNode | None) -> bool:
    """Play Next is offered: the Tournament is active and a node is ready
    (``next_node`` is :meth:`Tournament.find_next_playable_node`)."""
    return tournament.state == "active" and next_node is not None


# ---------------------------------------------------------------------------
# ANG-01f — the API detail payload.
# ---------------------------------------------------------------------------

# The payload's bracket groups, in render order (RR / Swiss stages first, then
# the elimination tree). Empty groups are omitted.
_PAYLOAD_BRACKET_TYPES: tuple[str, ...] = (
    "round_robin",
    "swiss",
    "group_play",
    "winners",
    "losers",
    "grand_final",
)


def _team_ref_or_none(team: Team | None) -> dict | None:
    return team_ref(team) if team is not None else None


def node_payload(node_view: dict) -> dict:
    """A :func:`node_view` dict as refs: the one node payload shared by the
    Tournament detail API, play-next and the League playoffs API
    (``bracket_payload``)."""
    unseeded = node_view["bracket_type"] == "group_play"
    return {
        "position": node_view["position"],
        "team_a": _team_ref_or_none(node_view["team_a"]),
        "team_b": _team_ref_or_none(node_view["team_b"]),
        # A trios / duos side has no Seeding (its seeds only settle a tie).
        "seed_a": None if unseeded else node_view["seed_a"],
        "seed_b": None if unseeded else node_view["seed_b"],
        "is_bye": node_view["is_bye"],
        "wins_a": node_view["wins_a"],
        "wins_b": node_view["wins_b"],
        "series_length": node_view["series_length"],
        "winner": _team_ref_or_none(node_view["winner"]),
        "games": [dict(game) for game in node_view["games"]],
    }


def _brackets_payload(tournament: Tournament) -> list[dict]:
    """``[{bracket_type, rounds: [{bracket_round, nodes}]}]`` for every
    non-empty sub-bracket, in ``_PAYLOAD_BRACKET_TYPES`` order."""
    rounds_by_type = _build_all_rounds(tournament)
    return [
        {
            "bracket_type": bracket_type,
            "rounds": [
                {
                    "bracket_round": section["bracket_round"],
                    "nodes": [node_payload(node) for node in section["nodes"]],
                }
                for section in rounds_by_type[bracket_type]
            ],
        }
        for bracket_type in _PAYLOAD_BRACKET_TYPES
        if rounds_by_type.get(bracket_type)
    ]


def _standings_payload(rows: list, team_by_id: dict) -> list[dict]:
    """``StandingsRow`` fields plus a ``team`` ref per row."""
    return [
        {**asdict(row), "team": _team_ref_or_none(team_by_id.get(row.team_id))}
        for row in rows
    ]


def _crosstable_leg_payload(leg: dict | None) -> dict | None:
    """A crosstable leg without the internal ``node_id``."""
    if leg is None:
        return None
    return {key: value for key, value in leg.items() if key != "node_id"}


def _crosstable_payload(crosstable: list) -> list[dict]:
    """:func:`_build_rr_crosstable` output as refs: each row's Team becomes a
    ``team_ref`` and each leg drops its ``node_id``."""
    return [
        {
            "team": _team_ref_or_none(row["team"]),
            "cells": [
                (
                    None
                    if cell is None
                    else {
                        "opponent_team_id": cell["opponent_team_id"],
                        **{
                            key: _crosstable_leg_payload(cell[key]) for key in _LEG_KEYS
                        },
                    }
                )
                for cell in row["cells"]
            ],
        }
        for row in crosstable
    ]


def sub_group_ref(sub_group: TournamentSubGroup | None) -> dict | None:
    """``{"id", "name"}`` for a trio / duo, or None."""
    if sub_group is None:
        return None
    return {"id": sub_group.id, "name": sub_group.name}


def _sub_group_payload(row: SubGroupRow) -> dict:
    """One Trios / Duos table row; ``mvp`` is per Player per Round, a Player's
    ``average_score`` and ``average_mvp`` per Round (null before any)."""

    def per_round(total: float, rounds: int) -> float | None:
        return round(total / rounds, 2) if rounds else None

    return {
        "sub_group": sub_group_ref(row.sub_group),
        "is_drawn": row.sub_group.is_drawn,
        "rank": row.rank,
        "matches_played": row.matches_played,
        "wins": row.wins,
        "losses": row.losses,
        "match_points": row.points,
        "round_wins": row.round_wins,
        "total_score": row.total_score,
        "average_mvp": per_round(row.mvp, sum(p.rounds for p in row.players)),
        "players": [
            {
                "player": player_ref(p.player),
                "rounds_played": p.rounds,
                "average_score": per_round(p.points, p.rounds),
                "average_mvp": per_round(p.mvp, p.rounds),
            }
            for p in row.players
        ],
    }


def _embedded(tournament: Tournament) -> bool:
    """The list queryset's ``annotated_embedded`` when present, else
    :func:`is_embedded` (a lone instance, e.g. the detail)."""
    annotated = getattr(tournament, "annotated_embedded", None)
    return is_embedded(tournament) if annotated is None else bool(annotated)


def owning_season(tournament: Tournament) -> Season | None:
    """The Season an in-League Tournament belongs to: through ``season_phase``
    (regional / Worlds), else the first referencing ``SeasonPhase`` (prefetched
    on the list). None for a sandbox Tournament."""
    if tournament.season_phase_id is not None:
        return tournament.season_phase.season
    if "season_phases" in getattr(tournament, "_prefetched_objects_cache", {}):
        # Prefetched (list): already ordered by ``ordinal`` with the Season.
        phases = list(tournament.season_phases.all())
        phase = phases[0] if phases else None
    else:
        phase = tournament.season_phases.select_related("season").first()
    return phase.season if phase is not None else None


def match_played_in(match: Match) -> League | Tournament | None:
    """What a Match was played for: its League (League playoffs included), its
    sandbox Tournament, or None for a Match set up on its own."""
    if match.season_id is not None:
        return match.season.league
    series_match = match.series_match.select_related("node__tournament").first()
    if series_match is None:
        return None
    tournament = series_match.node.tournament
    season = owning_season(tournament)
    return season.league if season is not None else tournament


def _season(tournament: Tournament) -> dict | None:
    season = owning_season(tournament)
    return season_ref(season) if season is not None else None


def tournament_fields(tournament: Tournament) -> dict:
    """A Tournament's own top-level fields (JSON-ready), shared by the list
    rows (``TournamentSerializer``) and :func:`build_tournament_detail`.

    ``format_label`` is the derived display label; ``embedded`` is true for an
    in-League Tournament, whose ``season`` ref is set (null for a sandbox
    one). ``active_play_job_id`` is play-run state and is not exposed.
    """
    return {
        "id": tournament.id,
        "name": tournament.name,
        "format": tournament.format,
        "format_label": format_label(tournament),
        "state": tournament.state,
        "team_assembly": tournament.team_assembly,
        "role_assignment_mode": tournament.role_assignment_mode,
        "champion": (
            team_ref(tournament.champion)
            if tournament.champion_id is not None
            else None
        ),
        "champion_sub_group": sub_group_ref(tournament.champion_sub_group),
        "embedded": _embedded(tournament),
        "season": _season(tournament),
        "final_series_length": tournament.final_series_length,
        "semifinal_series_length": tournament.semifinal_series_length,
        "quarterfinal_series_length": tournament.quarterfinal_series_length,
        "earlier_series_length": tournament.earlier_series_length,
        "wb_advancers": tournament.wb_advancers,
        "lb_advancers": tournament.lb_advancers,
        "swiss_rounds": tournament.swiss_rounds,
        "group_matches": tournament.group_matches,
        "rr_legs": tournament.rr_legs,
        "split_pool": tournament.split_pool,
        "manager": tournament.manager_id,
        # DRF's ISO-8601 rendering, so list rows and the detail match exactly.
        "created_at": DateTimeField().to_representation(tournament.created_at),
    }


def build_tournament_detail(tournament: Tournament) -> dict:
    """The ``GET /api/tournaments/<id>/`` payload (JSON-ready).

    :func:`tournament_fields` plus ``participants`` (``[{team, seed}]`` by
    seed), ``brackets``, ``rr_standings``, ``swiss_standings``, ``stage``,
    ``cut_labels`` (``{team_id (str): "wb" | "lb" | "out"}``, RR->DE seeding
    stage only), ``pool_size``, ``is_drawn``, ``rr_crosstable`` (the
    :func:`_build_rr_crosstable` grid as refs, ``[]`` outside RR / RR->DE),
    ``sub_groups`` (the Trios / Duos table, best first, ``[]`` otherwise)
    and ``can_play`` (active with a playable node).
    """
    participants = list(tournament.participants.select_related("team").order_by("seed"))
    team_by_id = {p.team_id: p.team for p in participants}
    has_finals = tournament.nodes.exclude(bracket_type="round_robin").exists()
    stage = _tournament_stage(tournament, has_finals)

    rr_standings: list[dict] = []
    rr_crosstable: list[dict] = []
    cut_labels: dict[str, str] = {}
    if tournament.format in ("round_robin", "round_robin_double_elim"):
        rr_rows = tournament.round_robin_standings()
        rr_standings = _standings_payload(rr_rows, team_by_id)
        rr_crosstable = _crosstable_payload(_build_rr_crosstable(tournament, rr_rows))
        if tournament.format == "round_robin_double_elim" and stage == "seeding":
            cut_labels = {
                str(team_id): label
                for team_id, label in _rrde_cut_labels(tournament, rr_rows).items()
            }
    swiss_standings: list[dict] = []
    if tournament.format == "swiss":
        swiss_standings = _standings_payload(tournament.swiss_standings(), team_by_id)

    entries = tournament.player_entries
    return {
        **tournament_fields(tournament),
        "participants": [
            {"team": team_ref(p.team), "seed": p.seed} for p in participants
        ],
        "brackets": _brackets_payload(tournament),
        "rr_standings": rr_standings,
        "swiss_standings": swiss_standings,
        "stage": stage,
        "cut_labels": cut_labels,
        "pool_size": entries.count(),
        "is_drawn": entries.filter(drawn_team__isnull=False).exists(),
        "rr_crosstable": rr_crosstable,
        "sub_groups": [
            _sub_group_payload(row)
            for row in (
                sub_group_standings(tournament) if tournament.group_size else []
            )
        ],
        # ``next_node`` itself is not sent.
        "can_play": _can_play(tournament, tournament.find_next_playable_node()),
    }


def pool_entries(tournament: Tournament) -> QuerySet[TournamentPlayerEntry]:
    """The Tournament's Player-pool entries by tier then Player, with the
    Player (and their Team) and drawn Team joined."""
    return tournament.player_entries.select_related(
        "player__team", "drawn_team", "sub_group"
    ).order_by("tier", "player_id")


def pool_entry_payload(entry: TournamentPlayerEntry) -> dict:
    """One pool entry: ``{player: player_ref, tier, drawn_team: team_ref | None,
    sub_group: sub_group_ref | None}``
    (the ``pool/`` GET row and every pool-write response)."""
    return {
        "player": player_ref(entry.player),
        "tier": entry.tier,
        "drawn_team": (
            team_ref(entry.drawn_team) if entry.drawn_team_id is not None else None
        ),
        "sub_group": sub_group_ref(entry.sub_group),
    }
