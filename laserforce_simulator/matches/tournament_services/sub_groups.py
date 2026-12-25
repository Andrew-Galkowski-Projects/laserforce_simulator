"""LG-02x-2 -- registering and drawing the trios / duos of a Trios / Duos
Tournament.

A Sub-group is made from Players already in the pool. A registered one (picked
by hand) stays as it is; :func:`draw_sub_groups` puts everyone else in balanced
Sub-groups and replaces only the Sub-groups an earlier draw made.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404

from matches.draw import deal_tiers
from matches.group_play import groups_per_match
from matches.models import Tournament, TournamentSubGroup
from matches.tournament_groups import group_noun
from matches.tournament_services.draw import require_pool_setup
from matches.tournament_services.errors import DrawNotReadyError
from teams.models import Player

if TYPE_CHECKING:
    from collections.abc import Iterable

NOT_SUB_GROUPS_MESSAGE = "This Tournament does not use trios or duos."
_NAME_MAX = TournamentSubGroup._meta.get_field("name").max_length


def require_sub_group_setup(tournament: Tournament) -> None:
    """The pool-setup guards, then the Trios / Duos rule (``ValidationError``)."""
    require_pool_setup(tournament)
    if not tournament.group_size:
        raise ValidationError(NOT_SUB_GROUPS_MESSAGE)


class SubGroupForm(forms.Form):
    """``player_ids``: pool Players without a Sub-group, exactly 3 for Trios or
    2 for Duos. ``name`` is optional: absent, the Players' names joined."""

    name = forms.CharField(max_length=_NAME_MAX, required=False)
    player_ids = forms.ModelMultipleChoiceField(queryset=Player.objects.none())

    def __init__(self, data: Any = None, *, tournament: Tournament) -> None:
        super().__init__(data)
        self.tournament = tournament
        self.fields["player_ids"].queryset = Player.objects.filter(
            tournament_entries__in=tournament.player_entries.filter(
                sub_group__isnull=True
            )
        )

    def clean_name(self) -> str:
        name = self.cleaned_data["name"]
        if name and self.tournament.sub_groups.filter(name=name).exists():
            raise ValidationError(
                "This Tournament already has a %(noun)s with that name.",
                code="name_taken",
                params={"noun": group_noun(self.tournament)},
            )
        return name

    def clean_player_ids(self) -> list[Player]:
        players = list(self.cleaned_data["player_ids"])
        size = self.tournament.group_size
        if len(players) != size:
            raise ValidationError(
                "A %(noun)s has %(size)d players.",
                code="wrong_size",
                params={"noun": group_noun(self.tournament), "size": size},
            )
        return players


def _free_name(tournament: Tournament, players: Iterable[Player]) -> str:
    """The Players' names joined, cut to fit and numbered when taken."""
    joined = " / ".join(p.name for p in players)
    taken = set(tournament.sub_groups.values_list("name", flat=True))
    name, k = joined[:_NAME_MAX].rstrip(), 2
    while name in taken:
        suffix = f" #{k}"
        name, k = f"{joined[: _NAME_MAX - len(suffix)].rstrip()}{suffix}", k + 1
    return name


def add_sub_group(
    tournament: Tournament,
    players: list[Player],
    *,
    name: str = "",
    is_drawn: bool = False,
) -> TournamentSubGroup:
    """Put pool ``players`` together (no guards: the callers have checked)."""
    group = TournamentSubGroup.objects.create(
        tournament=tournament,
        name=name or _free_name(tournament, players),
        is_drawn=is_drawn,
    )
    tournament.player_entries.filter(player__in=players).update(sub_group=group)
    return group


@transaction.atomic
def register_sub_group(
    tournament: Tournament, form: SubGroupForm
) -> TournamentSubGroup:
    """The Sub-group a valid ``form`` describes (guards first)."""
    require_sub_group_setup(tournament)
    return add_sub_group(
        tournament, form.cleaned_data["player_ids"], name=form.cleaned_data["name"]
    )


def split_up_sub_group(tournament: Tournament, sub_group_id: int) -> None:
    """Delete a Sub-group; its Players stay in the pool. ``Http404`` if unknown."""
    require_sub_group_setup(tournament)
    deleted, _ = tournament.sub_groups.filter(pk=sub_group_id).delete()
    if not deleted:
        raise Http404("That Sub-group is not in this Tournament.")


@transaction.atomic
def draw_sub_groups(tournament: Tournament) -> list[TournamentSubGroup]:
    """Put every Player outside a registered Sub-group in a drawn one, each with
    one Player from every strength tier. Raises ``DrawNotReadyError``, with no
    writes, when they do not divide or the field cannot fill one Match."""
    require_sub_group_setup(tournament)
    size, noun = tournament.group_size, group_noun(tournament)
    registered = tournament.sub_groups.filter(is_drawn=False).count()
    entries = list(
        tournament.player_entries.exclude(sub_group__is_drawn=False).select_related(
            "player"
        )
    )
    fewest = groups_per_match(size)
    if len(entries) % size or registered + len(entries) // size < fewest:
        raise DrawNotReadyError(
            f"The players without a registered {noun} must be divisible by {size}, "
            f"and there must be at least {fewest} {noun}s. There are "
            f"{len(entries)} players and {registered} registered {noun}s."
        )
    tournament.sub_groups.filter(is_drawn=True).delete()
    player_by_id = {e.player_id: e.player for e in entries}
    plans = deal_tiers([(p.id, p.overall_rating) for p in player_by_id.values()], size)
    return [
        add_sub_group(
            tournament, [player_by_id[i] for i in plan.player_ids], is_drawn=True
        )
        for plan in plans
    ]
