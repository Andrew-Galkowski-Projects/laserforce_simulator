from django.urls import include, path
from rest_framework.routers import DefaultRouter

from accounts.api_views import (
    MeAPIView,
    PasswordChangeAPIView,
    PasswordSetAPIView,
    RegisterAPIView,
    SelfInsertAPIView,
)
from accounts.oauth_api_views import (
    LinkAPIView,
    LinksAPIView,
    OAuthCallbackAPIView,
    OAuthCompleteAPIView,
    OAuthPendingAPIView,
    OAuthProvidersAPIView,
    OAuthStartAPIView,
)
from accounts.token_api_views import (
    TokenLogoutAPIView,
    TokenObtainAPIView,
    TokenRefreshAPIView,
)
from core.api_views import ArenaMapViewSet
from matches.api_views import (
    GameRoundViewSet,
    MatchViewSet,
    SaveBatchGamesAPIView,
    SaveBatchStatusAPIView,
    SimulateBatchAPIView,
    SimulateBatchStatusAPIView,
)
from matches.imported_game_api_views import ImportedGameViewSet
from matches.league_api_views import LeagueViewSet, SeasonViewSet
from matches.match_file_api_views import MatchFileAPIView
from matches.shared_game_api_views import (
    SharedGamePassAPIView,
    SharedGameResultsAPIView,
)
from matches.tournament_api_views.base import TournamentViewSet
from teams.api_views import PlayerViewSet, TeamViewSet

router = DefaultRouter()
router.register("teams", TeamViewSet, basename="team")
router.register("players", PlayerViewSet, basename="player")
router.register("matches", MatchViewSet, basename="match")
router.register("rounds", GameRoundViewSet, basename="gameround")
router.register("imported-games", ImportedGameViewSet, basename="importedgame")
router.register("maps", ArenaMapViewSet, basename="arenamap")
router.register("leagues", LeagueViewSet, basename="league")
router.register("seasons", SeasonViewSet, basename="season")
router.register("tournaments", TournamentViewSet, basename="tournament")

# ANG-01b — `save/<save_job_id>/` sits before `<job_id>/save/` because
# `simulate-batch/save/save/` matches both; Celery ids are UUIDs, so a batch
# job id of literally "save" does not occur in practice.
urlpatterns = router.urls + [
    # Games hosted on players' own PCs (ADR-0056).
    path("lobbies/", include("lobbies.urls")),
    # LIVE-09 - open to guests.
    path(
        "shared-games/",
        SharedGameResultsAPIView.as_view(),
        name="api_shared_games",
    ),
    path(
        "shared-games/pass/",
        SharedGamePassAPIView.as_view(),
        name="api_shared_games_pass",
    ),
    # ANG-01g — the Accounts API.
    path("accounts/me/", MeAPIView.as_view(), name="api_accounts_me"),
    path(
        "accounts/register/",
        RegisterAPIView.as_view(),
        name="api_accounts_register",
    ),
    path(
        "accounts/me/password/",
        PasswordChangeAPIView.as_view(),
        name="api_accounts_password",
    ),
    path(
        "accounts/me/password/set/",
        PasswordSetAPIView.as_view(),
        name="api_accounts_password_set",
    ),
    path(
        "accounts/me/self-insert/",
        SelfInsertAPIView.as_view(),
        name="api_accounts_self_insert",
    ),
    # UX-03 (ADR-0052) - Linked identities.
    path(
        "accounts/oauth/providers/",
        OAuthProvidersAPIView.as_view(),
        name="api_accounts_oauth_providers",
    ),
    path(
        "accounts/oauth/<str:provider>/start/",
        OAuthStartAPIView.as_view(),
        name="api_accounts_oauth_start",
    ),
    path(
        "accounts/oauth/<str:provider>/callback/",
        OAuthCallbackAPIView.as_view(),
        name="api_accounts_oauth_callback",
    ),
    # UX-03e (#648) - sign-up through a provider.
    path(
        "accounts/oauth/pending/",
        OAuthPendingAPIView.as_view(),
        name="api_accounts_oauth_pending",
    ),
    path(
        "accounts/oauth/complete/",
        OAuthCompleteAPIView.as_view(),
        name="api_accounts_oauth_complete",
    ),
    path("accounts/links/", LinksAPIView.as_view(), name="api_accounts_links"),
    path(
        "accounts/links/<str:provider>/",
        LinkAPIView.as_view(),
        name="api_accounts_link",
    ),
    # ANG-03 (ADR-0041) - JWT login / refresh / logout.
    path("token/", TokenObtainAPIView.as_view(), name="api_token_obtain"),
    path(
        "token/refresh/",
        TokenRefreshAPIView.as_view(),
        name="api_token_refresh",
    ),
    path(
        "token/logout/",
        TokenLogoutAPIView.as_view(),
        name="api_token_logout",
    ),
    # IMPORT-13 - a game server sends a finished match.
    path("match-files/", MatchFileAPIView.as_view(), name="api_match_files"),
    path(
        "simulate-batch/",
        SimulateBatchAPIView.as_view(),
        name="api_simulate_batch",
    ),
    path(
        "simulate-batch/save/<str:save_job_id>/",
        SaveBatchStatusAPIView.as_view(),
        name="api_save_batch_status",
    ),
    path(
        "simulate-batch/<str:job_id>/save/",
        SaveBatchGamesAPIView.as_view(),
        name="api_save_batch_games",
    ),
    path(
        "simulate-batch/<str:job_id>/",
        SimulateBatchStatusAPIView.as_view(),
        name="api_simulate_batch_status",
    ),
]
