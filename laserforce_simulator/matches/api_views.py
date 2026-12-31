from celery.result import AsyncResult
from django.contrib.auth.decorators import login_not_required
from django.db.models import Prefetch, QuerySet
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django_filters.utils import translate_validation
from rest_framework import serializers, status, views
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import Serializer
from rest_framework.viewsets import ReadOnlyModelViewSet

from accounts.permissions import get_owned_or_404, owned_game_round_q, owned_match_q
from laserforce_simulator.api.exceptions import (
    EnvelopeValidationError,
    validate_form_or_raise,
)
from laserforce_simulator.api.forms import plain_form_data
from laserforce_simulator.api.viewsets import ListOnlyFilterMixin
from matches import round_comparison
from matches.api_forms import CompareRoundsParamsForm
from matches.api_refs import round_ref
from matches.filters import GameEventFilterSet, GameRoundFilterSet, MatchFilterSet
from matches.forms import (
    MatchSetupForm,
    SaveBatchGamesForm,
    NewGameForm,
    SingleRoundSetupForm,
    TdfUploadForm,
)
from matches.job_status import build_batch_status_response, build_save_status_response
from matches.live_bundle import (
    NotPlayableError,
    live_payload,
    new_game_payload,
    simulator_files,
)
from matches.models import GameRound, Match, PlayerRoundState
from matches.playback import round_playback
from matches.serializers import (
    GameEventSerializer,
    GameRoundListSerializer,
    GameRoundSerializer,
    MatchDetailSerializer,
    MatchSerializer,
)
from matches.live_server.tickets import make_ticket
from matches.services import (
    MatchSetupError,
    build_heatmap,
    build_missile_log,
    build_round_comparison,
    build_round_player_report_data,
    build_round_report_data,
    check_matchup,
    create_sandbox_match,
    create_sandbox_round,
    resolve_batch_teams,
    round_player_report_filename,
    round_report_filename,
    round_timeline,
    shared_team_ids,
)
from matches.sim_helpers.pdf_report import build_round_player_report, build_round_report
from matches.simulation import BatchSimulator
from matches.tasks import save_games_task, simulate_batch_task
from matches.tdf_import import DuplicateLogError, TdfImportError, import_tdf


def _pdf_attachment(pdf_bytes: bytes, filename: str) -> HttpResponse:
    """A PDF download: raw, never enveloped."""
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


class SimulateBatchRequestSerializer(serializers.Serializer):
    team_red = serializers.IntegerField(min_value=1)
    team_blue = serializers.IntegerField(min_value=1)
    n = serializers.IntegerField(min_value=1, max_value=500)
    arena_map = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    master_seed = serializers.IntegerField(required=False, allow_null=True)


class JobNotComplete(APIException):
    """ANG-01b — 409: the batch Job a save targets has not reached SUCCESS."""

    status_code = 409
    default_code = "job_not_complete"
    default_detail = "The batch job is not complete."


def _int_or_none(raw: str | None) -> int | None:
    """Coerce a query param to int; return None on missing/invalid."""
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


# UX-01 — exempt from `LoginRequiredMiddleware` so an anonymous request gets
# DRF's 401 JSON rather than an HTML 302 to the login page; the settings-level
# `IsAuthenticated` is what actually gates it.
#
# ANG-01a — ordering comes from `AliasOrderingFilter` / `ordering` (with an
# `-id` tiebreak for stable pages), not from `get_queryset`.
#
# ANG-01b — gains a `create` (no `CreateModelMixin`), so PUT / PATCH / DELETE
# stay 405 with the `Allow` header.
@method_decorator(login_not_required, name="dispatch")
class MatchViewSet(ListOnlyFilterMixin, ReadOnlyModelViewSet):
    # Class-level queryset required by the DRF router for model introspection.
    # get_queryset() overrides this at request time.
    queryset = Match.objects.select_related("team_red", "team_blue", "winner")
    serializer_class = MatchSerializer
    filterset_class = MatchFilterSet
    ordering_fields = ("date_played", "id")
    ordering = ("-date_played",)
    ordering_tiebreak = ("-id",)

    def get_queryset(self) -> QuerySet[Match]:
        # ``game_rounds`` feeds ``MatchSerializer.get_round_ids`` (no N+1).
        return (
            Match.objects.filter(owned_match_q(self.request.user))
            .select_related("team_red", "team_blue", "winner")
            .prefetch_related("game_rounds")
        )

    def get_serializer_class(self) -> type[Serializer]:
        if self.action in ("retrieve", "create"):
            return MatchDetailSerializer
        return MatchSerializer

    def create(self, request: Request) -> Response:
        """Simulate a 2-round sandbox Match synchronously; 201 with the Match."""
        form = MatchSetupForm(
            data=plain_form_data(MatchSetupForm, request.data), user=request.user
        )
        validate_form_or_raise(form)
        try:
            match = create_sandbox_match(
                form.cleaned_data["team_red"],
                form.cleaned_data["team_blue"],
                form.cleaned_data["match_type"],
                arena_map=form.cleaned_data.get("arena_map"),
                user=request.user,
            )
        except MatchSetupError as exc:
            raise ValidationError(str(exc))
        match = self.get_queryset().get(pk=match.pk)
        return Response(self.get_serializer(match).data, status=status.HTTP_201_CREATED)


# UX-01 — exempt from `LoginRequiredMiddleware` so an anonymous request gets
# DRF's 401 JSON rather than an HTML 302 to the login page; the settings-level
# `IsAuthenticated` is what actually gates it.
@method_decorator(login_not_required, name="dispatch")
class GameRoundViewSet(ListOnlyFilterMixin, ReadOnlyModelViewSet):
    # Class-level queryset required by the DRF router for model introspection.
    # get_queryset() overrides this at request time.
    queryset = GameRound.objects.all()
    filterset_class = GameRoundFilterSet
    ordering_fields = ("date_played", "round_number", "id")
    ordering = ("-date_played",)
    ordering_tiebreak = ("-id",)

    def get_queryset(self) -> QuerySet[GameRound]:
        qs = GameRound.objects.filter(
            owned_game_round_q(self.request.user)
        ).select_related("match", "team_red", "team_blue", "winner")
        if self.action in ("retrieve", "create"):
            # ``round_scoreboard`` reuses this prefetch (names via ``player``).
            return qs.prefetch_related(
                Prefetch(
                    "player_states",
                    queryset=PlayerRoundState.objects.select_related("player"),
                )
            )
        return qs

    def get_serializer_class(self) -> type[Serializer]:
        if self.action in ("retrieve", "create"):
            return GameRoundSerializer
        return GameRoundListSerializer

    def create(self, request: Request) -> Response:
        """Simulate a standalone sandbox Round synchronously; 201 with the Round."""
        form = SingleRoundSetupForm(
            data=plain_form_data(SingleRoundSetupForm, request.data),
            user=request.user,
        )
        validate_form_or_raise(form)
        try:
            game_round = create_sandbox_round(
                form.cleaned_data["team_red"],
                form.cleaned_data["team_blue"],
                arena_map=form.cleaned_data.get("arena_map"),
                user=request.user,
            )
        except MatchSetupError as exc:
            raise ValidationError(str(exc))
        game_round = self.get_queryset().get(pk=game_round.pk)
        return Response(
            self.get_serializer(game_round).data, status=status.HTTP_201_CREATED
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="import",
        url_name="import",
        parser_classes=[MultiPartParser, FormParser],
    )
    def import_log(self, request: Request) -> Response:
        """IMPORT-04: store an uploaded ``.tdf``; 201 with where to watch it.

        A log this Account already imported is 200 with the Round it is, so a
        sender can retry.
        """
        form = TdfUploadForm(data=request.data, files=request.FILES)
        validate_form_or_raise(form)
        uploaded = form.cleaned_data["tdf_file"]
        status_code = status.HTTP_201_CREATED
        try:
            game_round = import_tdf(
                uploaded.read(), user=request.user, filename=uploaded.name
            )
        except DuplicateLogError as exc:
            game_round = exc.game_round
            status_code = status.HTTP_200_OK
        except TdfImportError as exc:
            raise EnvelopeValidationError(
                [{"code": "invalid", "message": str(exc), "field": "tdf_file"}]
            )
        return Response(
            {
                "round_id": game_round.pk,
                # The SPA's route, on the origin this request came to.
                "playback_url": request.build_absolute_uri(
                    f"/rounds/{game_round.pk}/playback"
                ),
            },
            status=status_code,
        )

    @action(detail=True, methods=["get"], url_path="events", url_name="events")
    def events(self, request: Request, pk: str | None = None) -> Response:
        """The round's events in fixed ``(timestamp, id)`` order, filterable."""
        game_round = self.get_object()
        # ANG-01b — the event log needs `full` fidelity (GEN-01 lazy upgrade).
        BatchSimulator().ensure_fidelity(game_round, "full")
        qs = game_round.events.select_related("actor", "target").order_by(
            "timestamp", "id"
        )
        fs = GameEventFilterSet(request.query_params, queryset=qs, request=request)
        if not fs.is_valid():
            raise translate_validation(fs.errors)
        qs = fs.qs
        page = self.paginate_queryset(qs)
        if page is not None:
            serializer = GameEventSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = GameEventSerializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"], url_path="timeline", url_name="timeline")
    def timeline(self, request: Request, pk: str | None = None) -> Response:
        """ANG-06e: the whole Event log (every event, movement included) in
        one unpaginated call; upgrades the round to ``full`` as ``events``
        does. Cross-Account and missing ids are 404 via ``get_object``."""
        game_round = self.get_object()
        BatchSimulator().ensure_fidelity(game_round, "full")
        return Response(round_timeline(game_round))

    @action(detail=True, methods=["get"], url_path="playback", url_name="playback")
    def playback(self, request: Request, pk: str | None = None) -> Response:
        """ANG-06f: the Round's Playback snapshots plus the beta map payload
        (ADR-0044); upgrades the round to ``full`` as ``timeline`` does.
        Cross-Account and missing ids are 404 via ``get_object``."""
        game_round = self.get_object()
        BatchSimulator().ensure_fidelity(game_round, "full")
        return Response(round_playback(game_round))

    @action(detail=True, methods=["get"], url_path="live", url_name="live")
    def live(self, request: Request, pk: str | None = None) -> Response:
        """LIVE-03: what the browser needs to replay the Round and let a person
        drop in to it; 400 with the reason when it cannot be played."""
        try:
            return Response(live_payload(self.get_object()))
        except NotPlayableError as exc:
            raise ValidationError(str(exc))

    @action(detail=False, methods=["get"], url_path="new-game", url_name="new-game")
    def new_game(self, request: Request) -> Response:
        """LIVE-07: two teams and a map for the browser to play from the start. Saves
        nothing, so it is a GET; 400 for a setup that cannot be played."""
        form = NewGameForm(request.query_params, user=request.user)
        validate_form_or_raise(form)
        try:
            return Response(
                new_game_payload(
                    form.cleaned_data["team_red"],
                    form.cleaned_data["team_blue"],
                    form.cleaned_data["arena_map"],
                )
            )
        except (MatchSetupError, NotPlayableError) as exc:
            raise ValidationError(str(exc))

    @action(detail=False, methods=["post"], url_path="shared-ticket", url_name="ticket")
    def shared_ticket(self, request: Request) -> Response:
        """LIVE-08: a ticket to host two teams on a map on the game server, which
        trusts it instead of a login. 400 for a setup that cannot be played."""
        form = NewGameForm(
            data=plain_form_data(NewGameForm, request.data), user=request.user
        )
        validate_form_or_raise(form)
        red, blue = form.cleaned_data["team_red"], form.cleaned_data["team_blue"]
        try:
            check_matchup(red, blue)
        except MatchSetupError as exc:
            raise ValidationError(str(exc))
        public = request.data.get("public") is True
        ticket = make_ticket(red.pk, blue.pk, form.cleaned_data["arena_map"].pk, public)
        return Response({"ticket": ticket})

    @action(detail=False, methods=["get"], url_path="live-engine", url_name="engine")
    def live_engine(self, request: Request) -> Response:
        """LIVE-03: the simulator's source files, for the browser to run."""
        return Response({"files": simulator_files()})

    @action(
        detail=True, methods=["get"], url_path="missile-log", url_name="missile-log"
    )
    def missile_log(self, request: Request, pk: str | None = None) -> Response:
        """RES-03 missile log (upgrades the round to ``combat`` fidelity)."""
        game_round = self.get_object()
        return Response({"round_id": game_round.id, **build_missile_log(game_round)})

    @action(detail=True, methods=["get"], url_path="heatmap", url_name="heatmap")
    def heatmap(self, request: Request, pk: str | None = None) -> Response:
        """RES-04 movement heatmap (upgrades the round to ``full`` fidelity)."""
        game_round = self.get_object()
        payload = build_heatmap(game_round)
        arena_map = payload["arena_map"]
        return Response(
            {
                "round_id": game_round.id,
                "has_map": payload["has_map"],
                "arena_map": (
                    {"id": arena_map.id, "name": arena_map.name}
                    if arena_map is not None
                    else None
                ),
                "zone_size": payload["zone_size"],
                "cell_occupancy_json": payload["cell_occupancy_json"],
                "player_roster": payload["player_roster"],
                "map_notice": payload["map_notice"],
            }
        )

    @action(detail=True, methods=["get"], url_path="report", url_name="report")
    def report(self, request: Request, pk: str | None = None) -> HttpResponse:
        """RV-03 round report — a raw PDF ``HttpResponse``, never enveloped.

        RV-05: upgrades the round to ``full`` fidelity first (as ``events``
        does) so the PDF's chart section plots the same events.
        """
        game_round = self.get_object()
        BatchSimulator().ensure_fidelity(game_round, "full")
        pdf_bytes = build_round_report(
            build_round_report_data(game_round), watermark=game_round.is_simulated
        )
        return _pdf_attachment(pdf_bytes, round_report_filename(game_round))

    @action(
        detail=True,
        methods=["get"],
        url_path=r"players/(?P<player_id>\d+)/report",
        url_name="player-report",
    )
    def player_report(
        self, request: Request, player_id: str, pk: str | None = None
    ) -> HttpResponse:
        """HX-03 one player's stat sheet for the round: a raw PDF, as ``report``.

        A player who did not play in the round is 404, before the round is
        upgraded to ``full`` fidelity.
        """
        game_round = self.get_object()
        states = game_round.player_states.select_related("player")
        get_object_or_404(states, player_id=player_id)
        BatchSimulator().ensure_fidelity(game_round, "full")
        # Read again: the upgrade rewrites the player rows.
        state = states.get(player_id=player_id)
        pdf_bytes = build_round_player_report(
            build_round_player_report_data(state), watermark=game_round.is_simulated
        )
        return _pdf_attachment(pdf_bytes, round_player_report_filename(state))

    @action(detail=False, methods=["get"], url_path="compare", url_name="compare")
    def compare(self, request: Request) -> Response:
        """RV-01 side-by-side comparison of two owned rounds sharing a team."""
        form = CompareRoundsParamsForm(
            data=plain_form_data(CompareRoundsParamsForm, request.query_params)
        )
        validate_form_or_raise(form)
        round_a: GameRound = get_owned_or_404(
            GameRound, request, id=form.cleaned_data["round_a"]
        )
        round_b: GameRound = get_owned_or_404(
            GameRound, request, id=form.cleaned_data["round_b"]
        )
        if not shared_team_ids(round_a, round_b):
            raise EnvelopeValidationError(
                [
                    {
                        "code": "invalid",
                        "message": (
                            "These rounds share no team, so there is nothing "
                            "to compare."
                        ),
                        "field": None,
                    }
                ]
            )
        comparison = build_round_comparison(round_a, round_b, request.user)
        return Response(
            {
                "round_a": round_ref(round_a),
                "round_b": round_ref(round_b),
                "stat_keys": list(round_comparison.COMPARE_STAT_KEYS),
                "team_ids": comparison["team_ids"],
                "points_series": comparison["points_series"],
                "deltas": comparison["deltas"],
            }
        )


# UX-01 — exempt from `LoginRequiredMiddleware` so an anonymous request gets
# DRF's 401 JSON rather than an HTML 302 to the login page; the settings-level
# `IsAuthenticated` is what actually gates it.
@method_decorator(login_not_required, name="dispatch")
class SimulateBatchAPIView(views.APIView):
    """POST /api/simulate-batch/ → enqueue a batch-sim Celery task.

    Returns ``{job_id, team_red_id, team_red_name, team_blue_id,
    team_blue_name, arena_map_id, n}`` (identical shape to the UI POST).
    ANG-01b — the team lookup is ownership-scoped (a foreign team reads as
    "Team {id} does not exist.").
    """

    def post(self, request: Request) -> Response:
        serializer = SimulateBatchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        team_red_id = data["team_red"]
        team_blue_id = data["team_blue"]
        n = data["n"]
        arena_map_id = data.get("arena_map")
        master_seed = data.get("master_seed")

        try:
            team_red, team_blue = resolve_batch_teams(
                team_red_id, team_blue_id, request.user
            )
        except MatchSetupError as exc:
            raise ValidationError(str(exc))

        async_result = simulate_batch_task.delay(
            team_red_id=team_red_id,
            team_blue_id=team_blue_id,
            n=n,
            arena_map_id=arena_map_id,
            master_seed=master_seed,
        )

        return Response(
            {
                "job_id": async_result.id,
                "team_red_id": team_red_id,
                "team_red_name": team_red.name,
                "team_blue_id": team_blue_id,
                "team_blue_name": team_blue.name,
                "arena_map_id": arena_map_id,
                "n": n,
            }
        )


# UX-01 — exempt from `LoginRequiredMiddleware` so an anonymous request gets
# DRF's 401 JSON rather than an HTML 302 to the login page; the settings-level
# `IsAuthenticated` is what actually gates it.
@method_decorator(login_not_required, name="dispatch")
class SimulateBatchStatusAPIView(views.APIView):
    """GET /api/simulate-batch/<job_id>/ → polling JSON.

    Same shape as ``/matches/simulate-batch/status/<job_id>/``.
    """

    def get(self, request: Request, job_id: str) -> Response:
        async_result = AsyncResult(job_id)
        team_red_id = _int_or_none(request.query_params.get("team_red_id"))
        team_blue_id = _int_or_none(request.query_params.get("team_blue_id"))
        arena_map_id = _int_or_none(request.query_params.get("arena_map_id"))
        return Response(
            build_batch_status_response(
                async_result,
                team_red_id=team_red_id,
                team_blue_id=team_blue_id,
                arena_map_id=arena_map_id,
            )
        )


@method_decorator(login_not_required, name="dispatch")
class SaveBatchGamesAPIView(views.APIView):
    """POST /api/simulate-batch/<job_id>/save/ → enqueue a save-games Job.

    The batch Job id is a capability token (no owner check on it); ownership
    is enforced on the input teams. The session is not used: the teams and
    the category ride in the body. Returns 200 ``{"job_id": <save job id>}``.
    """

    def post(self, request: Request, job_id: str) -> Response:
        form = SaveBatchGamesForm(
            data=plain_form_data(SaveBatchGamesForm, request.data)
        )
        validate_form_or_raise(form)
        cleaned = form.cleaned_data

        try:
            resolve_batch_teams(cleaned["team_red"], cleaned["team_blue"], request.user)
        except MatchSetupError as exc:
            raise ValidationError(str(exc))

        async_result = AsyncResult(job_id)
        if async_result.state != "SUCCESS":
            raise JobNotComplete()

        result = async_result.result
        if not isinstance(result, dict):
            result = {}
        if cleaned["game_type"] == "pick":
            game = cleaned["game"]
            picked = (result.get("game_seeds") or [])[game - 1 : game]
            if not picked:
                raise EnvelopeValidationError(
                    [
                        {
                            "code": "invalid",
                            "message": f"This batch has no game {game}.",
                            "field": "game",
                        }
                    ]
                )
            seeds = [[int(seed), flipped] for seed, flipped in picked]
        else:
            key = "avg_seeds" if cleaned["game_type"] == "avg" else "outlier_seeds"
            seeds = (result.get(key) or [])[: cleaned["n"]]
            if not seeds:
                raise ValidationError("No saved seeds for this category.")

        save_result = save_games_task.delay(
            team_red_id=cleaned["team_red"],
            team_blue_id=cleaned["team_blue"],
            seeds=seeds,
            n=len(seeds),
            arena_map_id=cleaned.get("arena_map"),
            manager_id=request.user.pk,
        )
        return Response({"job_id": save_result.id})


@method_decorator(login_not_required, name="dispatch")
class SaveBatchStatusAPIView(views.APIView):
    """GET /api/simulate-batch/save/<save_job_id>/ → save-job polling JSON.

    Byte-identical to the HTML ``save_batch_status`` body; never 4xxs (an
    unknown id reads as ``running``).
    """

    def get(self, request: Request, save_job_id: str) -> Response:
        return Response(build_save_status_response(AsyncResult(save_job_id)))
