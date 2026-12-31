"""IMPORT-13: ``POST /api/match-files/``, where a game server sends a match.

The one endpoint a Host key opens (``accounts.host_keys``). A signed-in Account can
use it too.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_not_required
from django.utils.decorators import method_decorator
from rest_framework import status, views
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication

from accounts.host_keys import HostKeyAuthentication
from laserforce_simulator.api.exceptions import (
    EnvelopeValidationError,
    validate_form_or_raise,
)

from .forms import MatchFileUploadForm
from .match_file_import import import_match_file
from .tdf_import import DuplicateLogError, TdfImportError


# `LoginRequiredMiddleware` would answer an anonymous request with an HTML 302;
# the settings-level `IsAuthenticated` gives DRF's 401 instead.
@method_decorator(login_not_required, name="dispatch")
class MatchFileAPIView(views.APIView):
    """Store a match file; 201 with its Rounds.

    A match this Account already has is 200 with the Rounds it is, so a server can
    send again when it did not hear back.
    """

    # JWT stays first: the 401's ``WWW-Authenticate`` is the first class's.
    authentication_classes = [
        JWTAuthentication,
        HostKeyAuthentication,
        SessionAuthentication,
    ]
    parser_classes = [MultiPartParser]

    def post(self, request: Request) -> Response:
        form = MatchFileUploadForm(data=request.data, files=request.FILES)
        validate_form_or_raise(form)
        uploaded = form.cleaned_data["match_file"]
        status_code = status.HTTP_201_CREATED
        try:
            game_rounds = import_match_file(
                uploaded.read(), user=request.user, filename=uploaded.name
            )
        except DuplicateLogError as exc:
            game_rounds = exc.game_rounds
            status_code = status.HTTP_200_OK
        except TdfImportError as exc:
            raise EnvelopeValidationError(
                [{"code": "invalid", "message": str(exc), "field": "match_file"}]
            )
        return Response(
            {
                "rounds": [
                    {
                        "round_id": game_round.pk,
                        "playback_url": request.build_absolute_uri(
                            f"/rounds/{game_round.pk}/playback"
                        ),
                    }
                    for game_round in game_rounds
                ]
            },
            status=status_code,
        )
