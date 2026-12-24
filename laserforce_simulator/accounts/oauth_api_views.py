"""UX-03 (ADR-0052) - Linked identities over the API (ADR-0039 envelope).

- ``GET oauth/providers/`` (anonymous): the configured providers.
- ``POST oauth/<provider>/start/`` (``purpose=link`` signed in, or
  ``purpose=signin`` by anyone): the provider's URL, plus the ``oauth_nonce``
  cookie.
- ``GET oauth/<provider>/callback/`` (anonymous): the one redirect URI to
  register per provider. It links, or (#647) signs a linked Account in with
  the refresh cookie. It always answers a 302 to a fixed SPA path and never
  reads a URL from the request.
- ``GET links/`` and ``DELETE links/<provider>/``: the signed-in Account's
  own Linked identities, reached only through ``request.user``.
"""

from __future__ import annotations

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponseRedirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from rest_framework import exceptions, status, views
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken

from laserforce_simulator.api.exceptions import validate_form_or_raise
from laserforce_simulator.api.forms import plain_form_data

from .api_forms import OAuthStartParamsForm
from .linking import (
    IdentityLinkedElsewhere,
    ProviderAlreadyLinked,
    account_for,
    link_identity,
    unlink,
)
from .models import LinkedIdentity, User
from .oauth_flow import (
    NONCE_COOKIE,
    PURPOSE_LINK,
    PURPOSE_SIGNIN,
    FlowExpired,
    FlowState,
    delete_nonce_cookie,
    new_flow,
    read_state,
    set_nonce_cookie,
    split_nonce_cookie,
)
from .providers import (
    ProviderError,
    authorization_url,
    configured_providers,
    fetch_identity,
    provider_name,
)
from .serializers import LinkedIdentitySerializer
from .token_api_views import set_refresh_cookie

ACCOUNT_PATH = "/account"
LOGIN_PATH = "/login"
HOME_PATH = "/"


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
            # Placeholder until #648 makes this branch sign-up.
            return HttpResponseRedirect(_signin_failure("not_linked", provider))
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
        return Response(status=status.HTTP_204_NO_CONTENT)
