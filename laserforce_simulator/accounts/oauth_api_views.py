"""UX-03 (ADR-0052) - Linked identities over the API (ADR-0039 envelope).

- ``GET oauth/providers/`` (anonymous): the configured providers.
- ``POST oauth/<provider>/start/`` (``purpose=link`` signed in, or
  ``purpose=signin`` by anyone): the provider's URL, plus the ``oauth_nonce``
  cookie.
- ``GET oauth/<provider>/callback/`` (anonymous): the one redirect URI to
  register per provider. It links, or (#647) signs a linked Account in with
  the refresh cookie, or (#648) starts sign-up for an unlinked identity (the
  ``oauth_pending`` cookie). It always answers a 302 to a fixed SPA path and
  never reads a URL from the request.
- ``GET oauth/pending/`` and ``POST oauth/complete/`` (anonymous, #648): the
  pending sign-up, and the account setup that makes the Account from it.
- ``GET links/`` and ``DELETE links/<provider>/``: the signed-in Account's
  own Linked identities, reached only through ``request.user``.
"""

from __future__ import annotations

from urllib.parse import urlencode

from django import forms
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponseRedirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from rest_framework import exceptions, status, views
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken

from laserforce_simulator.api.exceptions import (
    EnvelopeValidationError,
    validate_form_or_raise,
)
from laserforce_simulator.api.forms import plain_form_data

from .api_forms import OAuthStartParamsForm
from .api_views import save_or_username_taken
from .forms import ProviderSignupForm
from .linking import (
    IdentityLinkedElsewhere,
    LastSignInMethod,
    ProviderAlreadyLinked,
    account_for,
    create_account_from_identity,
    link_identity,
    unlink,
)
from .models import LinkedIdentity, User
from .oauth_flow import (
    NONCE_COOKIE,
    PENDING_COOKIE,
    PURPOSE_LINK,
    PURPOSE_SIGNIN,
    FlowExpired,
    FlowState,
    delete_nonce_cookie,
    delete_pending_cookie,
    new_flow,
    read_pending,
    read_state,
    set_nonce_cookie,
    set_pending_cookie,
    split_nonce_cookie,
)
from .providers import (
    ProviderError,
    ProviderIdentity,
    authorization_url,
    configured_providers,
    fetch_identity,
    provider_name,
)
from .serializers import LinkedIdentitySerializer, MeSerializer
from .token_api_views import set_refresh_cookie

ACCOUNT_PATH = "/account"
LOGIN_PATH = "/login"
HOME_PATH = "/"
SIGNUP_PATH = "/signup/complete"


def _configured_or_404(provider: str) -> str:
    if provider not in configured_providers():
        raise Http404("No such provider.")
    return provider


def _redirect_uri(request: Request, provider: str) -> str:
    return request.build_absolute_uri(
        reverse("api_accounts_oauth_callback", args=[provider])
    )


@method_decorator(login_not_required, name="dispatch")
class OAuthProvidersAPIView(views.APIView):
    """GET -> ``[{"id", "name"}]`` in ``configured_providers()`` order."""

    permission_classes = [AllowAny]

    def get(self, request: Request) -> Response:
        return Response(
            [{"id": p, "name": provider_name(p)} for p in configured_providers()]
        )


@method_decorator(login_not_required, name="dispatch")
class OAuthStartAPIView(views.APIView):
    """POST ``{"purpose": "link" | "signin"}`` -> ``{"url"}`` + ``oauth_nonce``.

    An unknown or unconfigured provider is 404; ``link`` while anonymous is
    401. ``AllowAny`` because sign-in starts anonymously; its state names no
    Account, even when the caller is signed in.
    """

    permission_classes = [AllowAny]

    def post(self, request: Request, provider: str) -> Response:
        _configured_or_404(provider)
        form = OAuthStartParamsForm(
            data=plain_form_data(OAuthStartParamsForm, request.data)
        )
        validate_form_or_raise(form)
        purpose = form.cleaned_data["purpose"]
        if purpose == PURPOSE_SIGNIN:
            # Whoever is signed in, a sign-in names no Account up front.
            user_id = None
        elif request.user.is_authenticated:
            user_id = request.user.pk
        else:
            raise exceptions.NotAuthenticated()
        state, nonce = new_flow(provider, purpose, user_id)
        response = Response(
            {
                "url": authorization_url(
                    provider, state, _redirect_uri(request, provider)
                )
            }
        )
        set_nonce_cookie(response, purpose, nonce)
        return response


def _failure(path: str, code: str, provider: str) -> str:
    return f"{path}?{urlencode({'error': code, 'provider': provider})}"


def _link_failure(code: str, provider: str) -> str:
    return _failure(ACCOUNT_PATH, code, provider)


def _signin_failure(code: str, provider: str) -> str:
    return _failure(LOGIN_PATH, code, provider)


@method_decorator(login_not_required, name="dispatch")
class OAuthCallbackAPIView(views.APIView):
    """GET (the provider sends the browser here) -> 302 to a fixed SPA path.

    No authentication class: the Account comes from the signed state, never
    from the request's session or header. Always deletes ``oauth_nonce``.
    """

    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    def get(self, request: Request, provider: str) -> HttpResponseRedirect:
        _configured_or_404(provider)
        hint, nonce = split_nonce_cookie(request.COOKIES.get(NONCE_COOKIE))
        try:
            state = read_state(request.query_params.get("state"), provider, nonce)
        except FlowExpired:
            # The state can't say what this was; the cookie's unsigned hint
            # picks one of the two fixed screens, sign-in unless it says link.
            failure = _link_failure if hint == PURPOSE_LINK else _signin_failure
            response = HttpResponseRedirect(failure("expired", provider))
        else:
            if state["purpose"] == PURPOSE_SIGNIN:
                response = self._signin(request, provider)
            else:
                response = HttpResponseRedirect(self._link(request, provider, state))
        delete_nonce_cookie(response)
        return response

    def _signin(self, request: Request, provider: str) -> HttpResponseRedirect:
        """A linked active Account gets the refresh cookie and ``/``.

        The Account is found by ``(provider, uid)`` alone, never by email
        (decision 13). The only place a provider signs anyone in.
        """
        try:
            identity = fetch_identity(
                provider, request.query_params, _redirect_uri(request, provider)
            )
        except ProviderError as error:
            return HttpResponseRedirect(_signin_failure(error.code, provider))
        user = account_for(identity)
        if user is None:
            # #648: sign-up through the provider. Nothing is written until
            # ``complete/``; the identity rides in the signed cookie.
            response = HttpResponseRedirect(SIGNUP_PATH)
            set_pending_cookie(response, identity)
            return response
        if not user.is_active:
            return HttpResponseRedirect(_signin_failure("inactive", provider))
        response = HttpResponseRedirect(HOME_PATH)
        set_refresh_cookie(response, str(RefreshToken.for_user(user)))
        return response

    def _link(self, request: Request, provider: str, state: FlowState) -> str:
        """The SPA path to land on; the only place a link is written."""
        user = User.objects.filter(pk=state["user"], is_active=True).first()
        if user is None:
            return f"{LOGIN_PATH}?error=expired"
        try:
            identity = fetch_identity(
                provider, request.query_params, _redirect_uri(request, provider)
            )
            link_identity(user, identity)
        except ProviderError as error:
            return _link_failure(error.code, provider)
        except IdentityLinkedElsewhere:
            return _link_failure("linked_elsewhere", provider)
        except ProviderAlreadyLinked:
            return _link_failure("already_linked", provider)
        return f"{ACCOUNT_PATH}?{urlencode({'linked': provider})}"


EXPIRED_MESSAGE = (
    "That sign-in took too long or was started in another browser. Try again."
)


def _pending_or_400(request: Request) -> ProviderIdentity:
    """The identity in ``oauth_pending``; 400 ``expired`` when there is none."""
    try:
        return read_pending(request.COOKIES.get(PENDING_COOKIE))
    except FlowExpired:
        raise EnvelopeValidationError(
            [{"code": "expired", "message": EXPIRED_MESSAGE, "field": None}]
        ) from None


@method_decorator(login_not_required, name="dispatch")
class OAuthPendingAPIView(views.APIView):
    """GET -> ``{"provider", "display_name", "email"}`` of the pending sign-up.

    The setup screen prefills from it. The uid stays in the cookie.
    """

    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    def get(self, request: Request) -> Response:
        identity = _pending_or_400(request)
        return Response(
            {
                "provider": identity.provider,
                "display_name": identity.display_name,
                "email": identity.email,
            }
        )


class LinkedElsewhere(exceptions.APIException):
    """409: another Account linked the identity between callback and complete."""

    status_code = 409
    default_code = "linked_elsewhere"

    def __init__(self, provider_label: str) -> None:
        # The SPA's ``linked_elsewhere`` wording for the callback.
        super().__init__(
            f"That {provider_label} account is already linked to another Account."
        )


@method_decorator(login_not_required, name="dispatch")
class OAuthCompleteAPIView(views.APIView):
    """POST ``{"username", "email", "invite"}`` -> 201 ``me``, signed in.

    Binds ``ProviderSignupForm`` against the pending identity and makes the
    Account (``create_account_from_identity``). Success sets the refresh
    cookie, as sign-in does, and deletes ``oauth_pending``.
    """

    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    def post(self, request: Request) -> Response:
        identity = _pending_or_400(request)
        form = ProviderSignupForm(
            data=plain_form_data(ProviderSignupForm, request.data),
            provider_label=provider_name(identity.provider),
        )
        validate_form_or_raise(form)
        try:
            user = save_or_username_taken(
                lambda: create_account_from_identity(form, identity),
                form.cleaned_data["username"],
            )
        except IdentityLinkedElsewhere as error:
            raise LinkedElsewhere(provider_name(identity.provider)) from error
        except forms.ValidationError as error:
            # The Invite's last use went between the form check and the save.
            raise EnvelopeValidationError(
                [
                    {
                        "code": error.code or "invalid",
                        "message": message,
                        "field": "invite",
                    }
                    for message in error.messages
                ]
            ) from error
        response = Response(MeSerializer(user).data, status=status.HTTP_201_CREATED)
        set_refresh_cookie(response, str(RefreshToken.for_user(user)))
        delete_pending_cookie(response)
        return response


_PROVIDER_ORDER = [value for value, _label in LinkedIdentity.PROVIDER_CHOICES]


@method_decorator(login_not_required, name="dispatch")
class LinksAPIView(views.APIView):
    """GET -> the Account's ``[{"provider", "display_name", "linked_at"}]``."""

    def get(self, request: Request) -> Response:
        links = sorted(
            LinkedIdentity.objects.filter(user=request.user),  # type: ignore[misc]
            key=lambda link: _PROVIDER_ORDER.index(link.provider),
        )
        return Response(LinkedIdentitySerializer(links, many=True).data)


@method_decorator(login_not_required, name="dispatch")
class LinkAPIView(views.APIView):
    """DELETE -> 204; no link at that provider (or no such provider) -> 404."""

    def delete(self, request: Request, provider: str) -> Response:
        try:
            unlink(request.user, provider)  # type: ignore[arg-type]
        except LinkedIdentity.DoesNotExist as error:
            raise exceptions.NotFound() from error
        except LastSignInMethod as error:
            raise LastSignInMethodConflict(provider_name(provider)) from error
        return Response(status=status.HTTP_204_NO_CONTENT)


class LastSignInMethodConflict(exceptions.APIException):
    """409: unlinking the only way an Account with no password signs in."""

    status_code = 409
    default_code = "last_sign_in_method"

    def __init__(self, provider_label: str) -> None:
        super().__init__(
            "Set a password or link another account before unlinking "
            f"{provider_label}."
        )
