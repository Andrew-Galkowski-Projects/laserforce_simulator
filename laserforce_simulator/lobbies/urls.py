from django.urls import path

from . import views

# Everything here must answer in the lobbies process: Tailscale sends it all of
# /api/lobbies/ (deploy/tailscale/serve.json).
urlpatterns = [
    path("", views.LobbiesAPIView.as_view(), name="api_lobbies"),
    path("joins/", views.JoinsAPIView.as_view(), name="api_lobby_joins"),
    path("remove/", views.RemoveAPIView.as_view(), name="api_lobby_remove"),
    path("manage/", views.ManageAPIView.as_view(), name="api_lobby_manage"),
    path("<str:lobby_id>/join/", views.JoinAPIView.as_view(), name="api_lobby_join"),
    path(
        "<str:lobby_id>/take-down/",
        views.TakeDownAPIView.as_view(),
        name="api_lobby_take_down",
    ),
]
