"""ANG-01g — the Accounts API (ADR-0039).

Plain ``APIView`` classes, each ``login_not_required`` on ``dispatch`` so an
anonymous request gets DRF's enveloped 401 JSON instead of the middleware's
HTML 302. The settings-level ``IsAuthenticated`` gates every view except
``RegisterAPIView`` (``AllowAny``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from django import forms
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.db import IntegrityError, transaction
from django.utils.decorators import method_decorator
from rest_framework import exceptions, status, views
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from laserforce_simulator.api.exceptions import (
    EnvelopeValidationError,
    form_errors_to_envelope,
    validate_form_or_raise,
)
from laserforce_simulator.api.forms import plain_form_data
from matches.shared_results import claim_guest_results
from teams.models import Player

from .api_forms import SelfInsertParamsForm
from .forms import (
    InviteUsedUp,
    ProviderSignupForm,
    RegisterForm,
    StyledPasswordChangeForm,
    StyledSetPasswordForm,
    UsernameForm,
    invite_used_up_error,
)
from .models import USERNAME_TAKEN_MESSAGE, User
from .permissions import get_owned_or_404
from .self_insert import (
    NOT_ELIGIBLE_MESSAGE,
    clear_self_insert,
    is_self_insert_eligible,
    set_self_insert,
)
from .serializers import MeSerializer

_T = TypeVar("_T")


SaveForm = RegisterForm | ProviderSignupForm | UsernameForm


def save_or_form_error(form: SaveForm, save: Callable[[], _T]) -> _T:
    """UX-03e - run ``save`` atomically; a check the valid ``form`` passed but
    the save then failed becomes that form's 400.

    - **Username or email race.** Two requests can both pass the form's
      check; the loser's insert then hits ``user_username_ci_unique`` or the
      email's unique constraint. Once the savepoint has rolled back, each
      value now taken (regardless of case) is the form's own error on its
      field: ``unique`` on ``username``, and the form's ``email_taken_error``
      on ``email``. An ``IntegrityError`` with neither taken is left alone.
    - **``InviteUsedUp``**: the Invite's last use went since the form check;
      ``invalid`` on ``invite``, as an unknown or used-up code is.
    """
    try:
        with transaction.atomic():
            return save()
    except InviteUsedUp:
        form.add_error("invite", invite_used_up_error())
    except IntegrityError:
        data = form.cleaned_data
        username, email = data["username"], data.get("email")
        if User.objects.filter(username__iexact=username).exists():
            form.add_error(
                "username",
                forms.ValidationError(USERNAME_TAKEN_MESSAGE, code="unique"),
            )
        if (
            not isinstance(form, UsernameForm)
            and email
            and User.objects.filter(email__iexact=email).exists()
        ):
            form.add_error("email", form.email_taken_error())
        if form.is_valid():
            raise
    raise EnvelopeValidationError(form_errors_to_envelope(form))


@method_decorator(login_not_required, name="dispatch")
class MeAPIView(views.APIView):
    """GET /api/accounts/me/ -> the logged-in Account in the ``me`` shape.

    PATCH (UX-03, #646) binds ``UsernameForm``: 200 ``me``, or 400 on
    ``field: "username"`` (``required`` / ``invalid`` / ``unique``).
    """

    def get(self, request: Request) -> Response:
        return Response(MeSerializer(request.user).data)

    def patch(self, request: Request) -> Response:
        form = UsernameForm(
            data=plain_form_data(UsernameForm, request.data),
            instance=request.user,
        )
        validate_form_or_raise(form)
        user = save_or_form_error(form, form.save)
        return Response(MeSerializer(user).data)


@method_decorator(login_not_required, name="dispatch")
class RegisterAPIView(views.APIView):
    """POST /api/accounts/register/ -> 201 ``me`` of the new Account.

    Binds ``RegisterForm``. Deliberately does **not** log the new Account in
    (login belongs to ANG-03); an authenticated caller keeps its own session.
    """

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        form = RegisterForm(data=plain_form_data(RegisterForm, request.data))
        validate_form_or_raise(form)
        user = save_or_form_error(form, form.save)
        claim_guest_results(request, user)
        return Response(MeSerializer(user).data, status=status.HTTP_201_CREATED)


@method_decorator(login_not_required, name="dispatch")
class PasswordChangeAPIView(views.APIView):
    """POST /api/accounts/me/password/ -> 204; the session survives."""

    def post(self, request: Request) -> Response:
        form = StyledPasswordChangeForm(
            request.user,
            data=plain_form_data(StyledPasswordChangeForm, request.data),
        )
        validate_form_or_raise(form)
        form.save()
        update_session_auth_hash(request, form.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class HasPassword(exceptions.APIException):
    """UX-03e - 409: Set a password is only for an Account with none."""

    status_code = 409
    default_code = "has_password"
    default_detail = "This Account already has a password. Use Change password."


@method_decorator(login_not_required, name="dispatch")
class PasswordSetAPIView(views.APIView):
    """POST /api/accounts/me/password/set/ -> 204 (UX-03e, #648).

    For an Account made through a provider, which has no usable password.
    Binds ``StyledSetPasswordForm`` (``new_password1`` / ``new_password2``);
    409 ``has_password`` when the Account already has one.
    """

    def post(self, request: Request) -> Response:
        if request.user.has_usable_password():
            raise HasPassword()
        form = StyledSetPasswordForm(
            request.user,
            data=plain_form_data(StyledSetPasswordForm, request.data),
        )
        validate_form_or_raise(form)
        form.save()
        update_session_auth_hash(request, form.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _player_id_param(request: Request) -> int:
    """``{"player": <id>}`` validated by ``SelfInsertParamsForm``.

    A non-object body is a 400 ``parse_error`` (``plain_form_data``); a bad
    ``player`` is a 400 ``required`` / ``invalid`` on ``field: "player"``.
    """
    form = SelfInsertParamsForm(
        data=plain_form_data(SelfInsertParamsForm, request.data)
    )
    validate_form_or_raise(form)
    return form.cleaned_data["player"]


@method_decorator(login_not_required, name="dispatch")
class SelfInsertAPIView(views.APIView):
    """PUT / DELETE /api/accounts/me/self-insert/ -- link / unlink the Self-insert."""

    def put(self, request: Request) -> Response:
        """``{"player": id}`` -> 200 ``me``.

        Missing or another Account's Player -> 404; a Player on an Unmanaged
        Team -> 400 ``not_eligible``, nothing written.
        """
        player = get_owned_or_404(
            Player.objects.select_related("team"),
            request,
            pk=_player_id_param(request),
        )
        if not is_self_insert_eligible(player, request.user):
            raise EnvelopeValidationError(
                [
                    {
                        "code": "not_eligible",
                        "message": NOT_ELIGIBLE_MESSAGE,
                        "field": None,
                    }
                ]
            )
        set_self_insert(request.user, player)  # type: ignore[arg-type]
        return Response(MeSerializer(request.user).data)

    def delete(self, request: Request) -> Response:
        """-> 204, idempotent; clears the stored column even when it drifted."""
        if request.user.self_insert_id is not None:  # type: ignore[union-attr]
            clear_self_insert(request.user)  # type: ignore[arg-type]
        return Response(status=status.HTTP_204_NO_CONTENT)
