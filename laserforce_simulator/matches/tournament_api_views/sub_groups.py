"""LG-02x-2 -- the trio / duo actions of ``TournamentViewSet``:
``POST sub-groups/`` and ``DELETE sub-groups/<id>/``. Drawing the rest is the
``draw/`` action. Same order as the pool writes: 404, guards, Form, service."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from laserforce_simulator.api.exceptions import validate_form_or_raise
from laserforce_simulator.api.forms import plain_form_data
from matches.tournament_api_views.errors import translate_tournament_errors
from matches.tournament_services.detail import build_tournament_detail
from matches.tournament_services.sub_groups import (
    SubGroupForm,
    register_sub_group,
    require_sub_group_setup,
    split_up_sub_group,
)

if TYPE_CHECKING:
    from matches.models import Tournament


class SubGroupActionsMixin:
    """Register a trio / duo from pool Players, and split one up."""

    if TYPE_CHECKING:
        # Provided by ``TournamentViewSet`` (``GenericViewSet``).
        def get_object(self) -> Tournament: ...

    @action(detail=True, methods=["post"], url_path="sub-groups", url_name="sub-groups")
    def sub_groups(self, request: Request, pk: str | None = None) -> Response:
        """Put pool Players together: 201 with the detail payload."""
        tournament = self.get_object()
        with translate_tournament_errors():
            require_sub_group_setup(tournament)
        form = SubGroupForm(
            plain_form_data(SubGroupForm, request.data), tournament=tournament
        )
        validate_form_or_raise(form)
        register_sub_group(tournament, form)
        return Response(
            build_tournament_detail(tournament), status=status.HTTP_201_CREATED
        )

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"sub-groups/(?P<sub_group_id>\d+)",
        url_name="sub-group",
    )
    def sub_group(
        self, request: Request, pk: str | None = None, sub_group_id: str = ""
    ) -> Response:
        """Split a trio / duo up (its Players stay in the pool): 204."""
        tournament = self.get_object()
        with translate_tournament_errors():
            split_up_sub_group(tournament, int(sub_group_id))
        return Response(status=status.HTTP_204_NO_CONTENT)
