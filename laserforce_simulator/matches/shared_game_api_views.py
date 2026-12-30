"""LIVE-09: ``/api/shared-games/``, for guests as well as Accounts."""

from __future__ import annotations

from django.contrib.auth.decorators import login_not_required
from django.utils.decorators import method_decorator
from rest_framework import views
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from .serializers import SharedGameResultSerializer
from .shared_results import make_pass, new_guest, owner_of, results_of

#: Results the page shows.
_NEWEST = 100


@method_decorator(login_not_required, name="dispatch")
class SharedGameResultsAPIView(views.APIView):
    """GET -> the caller's newest results, one a slot they played."""

    permission_classes = [AllowAny]

    def get(self, request: Request) -> Response:
        rows = results_of(owner_of(request))[:_NEWEST]
        return Response(SharedGameResultSerializer(rows, many=True).data)


@method_decorator(login_not_required, name="dispatch")
class SharedGamePassAPIView(views.APIView):
    """POST -> ``{"pass"}``, which tells the game server whose results these are. A
    browser that is nobody yet becomes a guest: it gets the ``lf_guest`` cookie."""

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        response = Response()
        owner = owner_of(request) or new_guest(response)
        response.data = {"pass": make_pass(owner)}
        return response
