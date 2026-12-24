"""UX-03a / UX-03d (spec #643): the linking and provider sign-in API.

``GET oauth/providers/``, ``POST oauth/<provider>/start/`` (``link`` /
``signin``), ``GET oauth/<provider>/callback/`` and ``GET`` / ``DELETE
links/``, through
``APIClient``. The only fake is the network (``FakeNetwork``) and the
credentials (``with_providers``).

The callback's hostile inputs each fail one condition alone: every other part
of the request is the one a real round trip would send.
"""

from __future__ import annotations

import time
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core import signing
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import LinkedIdentity, User
from accounts.oauth_flow import NONCE_COOKIE, PENDING_COOKIE, STATE_SALT, read_pending
from accounts.tests.provider_fakes import (
    DISCORD_TOKEN_URL,
    DISCORD_USER,
    GOOGLE_USER,
    STEAM_ID,
    STEAM_LOGIN_URL,
    FakeNetwork,
    discord_replies,
    google_replies,
    http_error,
    persona,
    steam_params,
    steam_replies,
    steam_summaries_url,
    with_providers,
)
from accounts.providers import ProviderIdentity, network
from accounts.token_api_views import REFRESH_COOKIE_NAME

PROVIDERS_URL = reverse("api_accounts_oauth_providers")
LINKS_URL = reverse("api_accounts_links")
DISCORD_UID = str(DISCORD_USER["id"])
GOOGLE_EMAIL = str(GOOGLE_USER["email"])


def start_url(provider: str) -> str:
    return reverse("api_accounts_oauth_start", args=[provider])


def callback_url(provider: str) -> str:
    return reverse("api_accounts_oauth_callback", args=[provider])


def link_url(provider: str) -> str:
    return reverse("api_accounts_link", args=[provider])


def _codes(response: Any) -> list[str]:
    return [error["code"] for error in response.json()["errors"]]


class _Base(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user("linker@example.com", "pw-linker-1")
        self.other = User.objects.create_user("other@example.com", "pw-other-1")
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.network = FakeNetwork({**discord_replies(), **google_replies()})
        patcher = mock.patch.object(network, "http_json", self.network)
        patcher.start()
        self.addCleanup(patcher.stop)


# --- providers -------------------------------------------------------------


@with_providers
class ProvidersTests(_Base):
    def test_lists_the_configured_providers_in_order(self) -> None:
        response = APIClient().get(PROVIDERS_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["data"],
            [{"id": "discord", "name": "Discord"}, {"id": "google", "name": "Google"}],
        )

    @override_settings(GOOGLE_CLIENT_SECRET="")
    def test_an_unconfigured_provider_is_left_out(self) -> None:
        data = APIClient().get(PROVIDERS_URL).json()["data"]
        self.assertEqual([entry["id"] for entry in data], ["discord"])

    @override_settings(DESKTOP_APP=True)
    def test_the_desktop_app_lists_none(self) -> None:
        self.assertEqual(APIClient().get(PROVIDERS_URL).json()["data"], [])


# --- start -----------------------------------------------------------------


@with_providers
class StartTests(_Base):
    def _start(self, provider: str = "discord", **body: Any) -> Any:
        return self.api.post(
            start_url(provider), body or {"purpose": "link"}, format="json"
        )

    def test_returns_the_providers_url_with_a_signed_state(self) -> None:
        response = self._start()
        self.assertEqual(response.status_code, 200)
        url = response.json()["data"]["url"]
        parts = urlsplit(url)
        self.assertEqual(
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            "https://discord.com/oauth2/authorize",
        )
        query = parse_qs(parts.query)
        self.assertEqual(
            query["redirect_uri"],
            ["http://testserver/api/accounts/oauth/discord/callback/"],
        )
        state = signing.loads(query["state"][0], salt=STATE_SALT, max_age=600)
        self.assertEqual(
            state,
            {
                "provider": "discord",
                "purpose": "link",
                "user": self.user.pk,
                "nonce": state["nonce"],
            },
        )
        # #647: the cookie is `<purpose>.<nonce>`, so an untrusted state still
        # knows which screen to land on.
        self.assertEqual(response.cookies[NONCE_COOKIE].value, f"link.{state['nonce']}")

    @override_settings(ALLOWED_HOSTS=["lf.example"])
    def test_the_redirect_uri_is_https_behind_the_proxy(self) -> None:
        response = self.api.post(
            start_url("google"),
            {"purpose": "link"},
            format="json",
            # Funnel's hop: plain HTTP to gunicorn, the public Host, the proto.
            HTTP_X_FORWARDED_PROTO="https",
            HTTP_HOST="lf.example",
        )
        query = parse_qs(urlsplit(response.json()["data"]["url"]).query)
        self.assertEqual(
            query["redirect_uri"],
            ["https://lf.example/api/accounts/oauth/google/callback/"],
        )

    def test_the_nonce_cookie(self) -> None:
        cookie = self._start().cookies[NONCE_COOKIE]
        self.assertGreaterEqual(len(cookie.value), 32)
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["path"], "/api/accounts/oauth/")
        self.assertEqual(int(cookie["max-age"]), 600)
        self.assertTrue(cookie["secure"])

    @override_settings(DEBUG=True)
    def test_the_nonce_cookie_is_not_secure_in_debug(self) -> None:
        self.assertFalse(self._start().cookies[NONCE_COOKIE]["secure"])

    @override_settings(REFRESH_COOKIE_SECURE=False)
    def test_the_nonce_cookie_is_not_secure_when_the_setting_is_off(self) -> None:
        self.assertFalse(self._start().cookies[NONCE_COOKIE]["secure"])

    def test_each_start_gets_a_new_nonce(self) -> None:
        first = self._start().cookies[NONCE_COOKIE].value
        self.assertNotEqual(first, self._start().cookies[NONCE_COOKIE].value)

    def test_link_needs_a_signed_in_account(self) -> None:
        response = APIClient().post(
            start_url("discord"), {"purpose": "link"}, format="json"
        )
        self.assertEqual(response.status_code, 401)
        self.assertNotIn(NONCE_COOKIE, response.cookies)

    def test_purpose_is_required(self) -> None:
        response = self.api.post(start_url("discord"), {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["errors"][0]["field"], "purpose")
        self.assertEqual(_codes(response), ["required"])

    def _state(self, response: Any) -> Any:
        query = parse_qs(urlsplit(response.json()["data"]["url"]).query)
        return signing.loads(query["state"][0], salt=STATE_SALT, max_age=600)

    def test_signin_starts_anonymously_with_no_user(self) -> None:
        response = APIClient().post(
            start_url("discord"), {"purpose": "signin"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        state = self._state(response)
        self.assertEqual((state["purpose"], state["user"]), ("signin", None))
        self.assertEqual(
            response.cookies[NONCE_COOKIE].value, f"signin.{state['nonce']}"
        )

    def test_a_signed_in_signin_start_still_has_no_user(self) -> None:
        response = self._start(purpose="signin")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._state(response)["user"])

    def test_an_unknown_purpose_is_invalid_choice(self) -> None:
        response = self._start(purpose="admin")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(_codes(response), ["invalid_choice"])

    def test_an_anonymous_unknown_purpose_is_400_not_401(self) -> None:
        response = APIClient().post(
            start_url("discord"), {"purpose": "admin"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_an_unknown_provider_is_404(self) -> None:
        response = self._start("myspace")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(_codes(response), ["not_found"])

    @override_settings(DISCORD_CLIENT_SECRET="")
    def test_an_unconfigured_provider_is_404(self) -> None:
        self.assertEqual(self._start().status_code, 404)

    @override_settings(DESKTOP_APP=True)
    def test_the_desktop_app_has_no_provider_to_start(self) -> None:
        self.assertEqual(self._start().status_code, 404)

    def test_start_touches_no_network(self) -> None:
        self._start()
        self.assertEqual(self.network.calls, [])


# --- callback --------------------------------------------------------------


@with_providers
class CallbackTests(_Base):
    def _start(self, provider: str = "discord") -> str:
        """Start a link as ``self.user``; the client keeps the nonce cookie.
        Returns the signed state."""
        response = self.api.post(
            start_url(provider), {"purpose": "link"}, format="json"
        )
        assert response.status_code == 200, response.content
        query = parse_qs(urlsplit(response.json()["data"]["url"]).query)
        return query["state"][0]

    def _callback(self, provider: str = "discord", **params: str) -> Any:
        return self.api.get(callback_url(provider), params)

    def _assert_redirect(self, response: Any, location: str) -> None:
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], location)

    def _assert_nothing_linked(self, response: Any) -> None:
        self.assertFalse(LinkedIdentity.objects.exists())
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)

    def _assert_nonce_deleted(self, response: Any) -> None:
        cookie = response.cookies[NONCE_COOKIE]
        self.assertEqual(cookie.value, "")
        self.assertEqual(cookie["path"], "/api/accounts/oauth/")
        self.assertEqual(int(cookie["max-age"]), 0)

    # success

    def test_links_and_lands_on_the_account_screen(self) -> None:
        state = self._start()
        response = self._callback(code="c-1", state=state)
        self._assert_redirect(response, "/account?linked=discord")
        link = LinkedIdentity.objects.get()
        self.assertEqual(
            (link.user, link.provider, link.uid, link.display_name),
            (self.user, "discord", DISCORD_UID, "Nelly"),
        )
        self._assert_nonce_deleted(response)
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)

    def test_the_token_exchange_sends_the_registered_redirect_uri(self) -> None:
        self._callback(code="c-1", state=self._start())
        token = self.network.calls[0]
        self.assertEqual(token["url"], DISCORD_TOKEN_URL)
        self.assertEqual(
            token["data"]["redirect_uri"],
            "http://testserver/api/accounts/oauth/discord/callback/",
        )

    def test_google_links_too(self) -> None:
        response = self._callback("google", code="g", state=self._start("google"))
        self._assert_redirect(response, "/account?linked=google")
        self.assertEqual(LinkedIdentity.objects.get().provider, "google")

    def test_the_callback_needs_no_signed_in_client(self) -> None:
        state = self._start()
        anonymous = APIClient()
        anonymous.cookies[NONCE_COOKIE] = self.api.cookies[NONCE_COOKIE].value
        response = anonymous.get(callback_url("discord"), {"code": "c", "state": state})
        self._assert_redirect(response, "/account?linked=discord")
        self.assertEqual(LinkedIdentity.objects.get().user, self.user)

    def test_the_callback_reads_no_credentials_from_the_request(self) -> None:
        # The Account comes from the state alone: a bad header is not a 401.
        state = self._start()
        browser = APIClient()
        browser.cookies[NONCE_COOKIE] = self.api.cookies[NONCE_COOKIE].value
        response = browser.get(
            callback_url("discord"),
            {"code": "c", "state": state},
            HTTP_AUTHORIZATION="Bearer not-a-token",
        )
        self._assert_redirect(response, "/account?linked=discord")

    def test_linking_the_same_identity_again_succeeds(self) -> None:
        self._callback(code="c", state=self._start())
        response = self._callback(code="c", state=self._start())
        self._assert_redirect(response, "/account?linked=discord")
        self.assertEqual(LinkedIdentity.objects.count(), 1)

    # the linking guards

    def test_an_identity_on_another_account_is_linked_elsewhere(self) -> None:
        LinkedIdentity.objects.create(
            user=self.other, provider="discord", uid=DISCORD_UID
        )
        response = self._callback(code="c", state=self._start())
        self._assert_redirect(
            response, "/account?error=linked_elsewhere&provider=discord"
        )
        self.assertEqual(LinkedIdentity.objects.get().user, self.other)
        self._assert_nonce_deleted(response)

    def test_a_second_identity_for_the_provider_is_already_linked(self) -> None:
        LinkedIdentity.objects.create(user=self.user, provider="discord", uid="999")
        response = self._callback(code="c", state=self._start())
        self._assert_redirect(
            response, "/account?error=already_linked&provider=discord"
        )
        self.assertEqual(LinkedIdentity.objects.get().uid, "999")

    def test_a_state_user_that_is_gone_goes_to_login(self) -> None:
        state = self._start()
        self.user.delete()
        response = self._callback(code="c", state=state)
        self._assert_redirect(response, "/login?error=expired&provider=discord")
        self._assert_nothing_linked(response)
        self._assert_nonce_deleted(response)
        self.assertEqual(self.network.calls, [])

    def test_a_state_user_that_is_inactive_goes_to_login(self) -> None:
        state = self._start()
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        response = self._callback(code="c", state=state)
        self._assert_redirect(response, "/login?error=expired&provider=discord")
        self._assert_nothing_linked(response)

    def test_an_unknown_provider_is_a_plain_404(self) -> None:
        response = self._callback("myspace", code="c", state=self._start())
        self.assertEqual(response.status_code, 404)
        self.assertFalse(LinkedIdentity.objects.exists())

    @override_settings(DISCORD_CLIENT_SECRET="")
    def test_an_unconfigured_provider_is_404(self) -> None:
        self.assertEqual(self._callback(code="c").status_code, 404)


# --- callback hostile inputs, once per purpose (#644, #647) -----------------


@with_providers
class _HostileCallback(_Base):
    """Each test fails one condition alone. Run for ``link`` and ``signin``.

    For ``signin`` the identities are linked to ``self.user`` up front, so a
    callback that let any of these through would sign someone in: no test may
    see a refresh cookie or a new link.
    """

    __test__ = False
    PURPOSE = ""
    FAILURE_PATH = ""
    SUCCESS = {"discord": "", "google": ""}

    def setUp(self) -> None:
        super().setUp()
        self.browser = self.api

    def _start(self, provider: str = "discord") -> str:
        response = self.browser.post(
            start_url(provider), {"purpose": self.PURPOSE}, format="json"
        )
        assert response.status_code == 200, response.content
        return parse_qs(urlsplit(response.json()["data"]["url"]).query)["state"][0]

    def _callback(self, provider: str = "discord", **params: str) -> Any:
        return self.browser.get(callback_url(provider), params)

    def _links(self) -> list[tuple[int, str, str]]:
        return list(LinkedIdentity.objects.values_list("user", "provider", "uid"))

    def _assert_refused(
        self, response: Any, code: str, provider: str = "discord", path: str = ""
    ) -> None:
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"],
            f"{path or self.FAILURE_PATH}?error={code}&provider={provider}",
        )
        self.assertEqual(self._links(), self.links_before)
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)
        self.assertEqual(response.cookies[NONCE_COOKIE].value, "")

    def _assert_expired(self, response: Any, provider: str = "discord") -> None:
        self._assert_refused(response, "expired", provider)
        self.assertEqual(self.network.calls, [])

    # the state and the nonce

    def test_a_tampered_state_is_expired(self) -> None:
        state = self._start()
        tampered = state[:-1] + ("A" if state[-1] != "A" else "B")
        self._assert_expired(self._callback(code="c", state=tampered))

    def test_a_state_signed_by_another_salt_is_expired(self) -> None:
        self._start()
        nonce = self.browser.cookies[NONCE_COOKIE].value.split(".", 1)[1]
        forged = signing.dumps(
            {
                "provider": "discord",
                "purpose": self.PURPOSE,
                "user": self.user.pk,
                "nonce": nonce,
            }
        )
        self._assert_expired(self._callback(code="c", state=forged))

    def test_a_state_older_than_ten_minutes_is_expired(self) -> None:
        state = self._start()
        later = time.time() + 601
        with mock.patch("django.core.signing.time.time", return_value=later):
            response = self._callback(code="c", state=state)
        self._assert_expired(response)

    def test_a_state_just_inside_ten_minutes_is_accepted(self) -> None:
        state = self._start()
        later = time.time() + 590
        with mock.patch("django.core.signing.time.time", return_value=later):
            response = self._callback(code="c", state=state)
        self.assertEqual(response["Location"], self.SUCCESS["discord"])

    def test_a_state_for_another_provider_is_expired(self) -> None:
        state = self._start("discord")
        self._assert_expired(
            self._callback("google", code="c", state=state), provider="google"
        )

    def test_no_nonce_cookie_is_expired_on_the_login_screen(self) -> None:
        # No cookie, no purpose hint: the sign-in screen, whatever the state.
        state = self._start()
        del self.browser.cookies[NONCE_COOKIE]
        response = self._callback(code="c", state=state)
        self._assert_refused(response, "expired", path="/login")

    def test_a_nonce_cookie_that_differs_is_expired(self) -> None:
        state = self._start()
        self.browser.cookies[NONCE_COOKIE] = f"{self.PURPOSE}.someone-elses-nonce"
        self._assert_expired(self._callback(code="c", state=state))

    def test_a_nonce_cookie_from_an_older_start_is_expired(self) -> None:
        # Two starts: the cookie holds the second nonce, the first state fails.
        first = self._start()
        self._start()
        self._assert_expired(self._callback(code="c", state=first))

    def test_no_state_is_expired(self) -> None:
        self._start()
        self._assert_expired(self._callback(code="c"))

    # the provider's answer

    def test_access_denied_is_cancelled(self) -> None:
        response = self._callback(error="access_denied", state=self._start())
        self._assert_refused(response, "cancelled")

    def test_a_token_exchange_400_is_provider(self) -> None:
        self.network.replies[("POST", DISCORD_TOKEN_URL)] = http_error(
            DISCORD_TOKEN_URL
        )
        response = self._callback(code="c", state=self._start())
        self._assert_refused(response, "provider")

    # the redirect target is fixed

    def test_next_and_a_url_in_the_request_are_ignored(self) -> None:
        response = self._callback(
            code="c",
            state=self._start(),
            next="https://evil.example",
            return_to="https://evil.example/x",
            redirect_uri="https://evil.example/cb",
        )
        self.assertEqual(response["Location"], self.SUCCESS["discord"])

    def test_next_is_ignored_on_a_failure_too(self) -> None:
        self._start()
        response = self._callback(code="c", next="https://evil.example")
        self._assert_expired(response)


class LinkCallbackHostileTests(_HostileCallback):
    __test__ = True
    PURPOSE = "link"
    FAILURE_PATH = "/account"
    SUCCESS = {"discord": "/account?linked=discord", "google": "/account?linked=google"}

    def setUp(self) -> None:
        super().setUp()
        self.links_before: list[tuple[int, str, str]] = []


class SigninCallbackHostileTests(_HostileCallback):
    __test__ = True
    PURPOSE = "signin"
    FAILURE_PATH = "/login"
    SUCCESS = {"discord": "/", "google": "/"}

    def setUp(self) -> None:
        super().setUp()
        self.browser = APIClient()
        LinkedIdentity.objects.create(
            user=self.user, provider="discord", uid=DISCORD_UID
        )
        LinkedIdentity.objects.create(
            user=self.user, provider="google", uid=GOOGLE_USER["sub"]
        )
        self.links_before = self._links()


@with_providers
class UntrustedLandingTests(_Base):
    """The cookie's purpose part only picks one of the two fixed paths."""

    def _callback_with_cookie(self, value: str) -> Any:
        browser = APIClient()
        browser.cookies[NONCE_COOKIE] = value
        return browser.get(callback_url("discord"), {"code": "c", "state": "bad"})

    def test_a_link_hint_lands_on_the_account_screen(self) -> None:
        response = self._callback_with_cookie("link.n")
        self.assertEqual(
            response["Location"], "/account?error=expired&provider=discord"
        )

    def test_a_signin_hint_lands_on_the_login_screen(self) -> None:
        response = self._callback_with_cookie("signin.n")
        self.assertEqual(response["Location"], "/login?error=expired&provider=discord")

    def test_a_garbled_cookie_lands_on_the_login_screen(self) -> None:
        for value in ("garbage", "admin.n", "https://evil.example/.n", ".n", "link"):
            with self.subTest(value=value):
                response = self._callback_with_cookie(value)
                self.assertEqual(
                    response["Location"], "/login?error=expired&provider=discord"
                )
                self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)


# --- sign-in (UX-03d, #647) ------------------------------------------------


@with_providers
class SigninCallbackTests(_Base):
    """``purpose=signin``: the browser is anonymous from start to callback."""

    def setUp(self) -> None:
        super().setUp()
        self.browser = APIClient()

    def _start(self, provider: str = "discord") -> str:
        response = self.browser.post(
            start_url(provider), {"purpose": "signin"}, format="json"
        )
        assert response.status_code == 200, response.content
        return parse_qs(urlsplit(response.json()["data"]["url"]).query)["state"][0]

    def _callback(self, provider: str = "discord", **params: str) -> Any:
        return self.browser.get(callback_url(provider), params)

    def _link(
        self, user: User, provider: str = "discord", uid: str = DISCORD_UID
    ) -> LinkedIdentity:
        return LinkedIdentity.objects.create(user=user, provider=provider, uid=uid)

    def _assert_refused(self, response: Any, location: str) -> None:
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], location)
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)

    def test_a_linked_account_is_signed_in_and_lands_home(self) -> None:
        self._link(self.user)
        response = self._callback(code="c", state=self._start())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/")
        cookie = response.cookies[REFRESH_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["path"], "/api/token/")
        self.assertEqual(response.cookies[NONCE_COOKIE].value, "")

    def test_the_refresh_cookie_refreshes_into_the_linked_account(self) -> None:
        self._link(self.user)
        cookie = self._callback(code="c", state=self._start()).cookies[
            REFRESH_COOKIE_NAME
        ]
        client = APIClient()
        client.cookies[REFRESH_COOKIE_NAME] = cookie.value
        refreshed = client.post(reverse("api_token_refresh"))
        self.assertEqual(refreshed.status_code, 200, refreshed.content)
        access = refreshed.json()["data"]["access"]
        me = APIClient().get(
            reverse("api_accounts_me"), HTTP_AUTHORIZATION=f"Bearer {access}"
        )
        self.assertEqual(me.json()["data"]["email"], self.user.email)

    def test_signing_in_writes_no_link(self) -> None:
        self._link(self.user)
        self._callback(code="c", state=self._start())
        self.assertEqual(LinkedIdentity.objects.count(), 1)

    def test_a_linked_inactive_account_is_refused(self) -> None:
        self._link(self.user)
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        response = self._callback(code="c", state=self._start())
        self._assert_refused(response, "/login?error=inactive&provider=discord")

    def test_an_identity_no_account_linked_goes_to_sign_up(self) -> None:
        # #648: sign-up through the provider; nothing is written until complete.
        self._link(self.other, uid="someone-else")
        users = User.objects.count()
        response = self._callback(code="c", state=self._start())
        self._assert_refused(response, "/signup/complete")
        self.assertEqual(User.objects.count(), users)
        self.assertEqual(LinkedIdentity.objects.count(), 1)
        self.assertEqual(
            read_pending(response.cookies[PENDING_COOKIE].value),
            ProviderIdentity(
                provider="discord",
                uid=DISCORD_UID,
                display_name="Nelly",
                email=str(DISCORD_USER["email"]),
            ),
        )

    def test_the_pending_cookie(self) -> None:
        cookie = self._callback(code="c", state=self._start()).cookies[PENDING_COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["path"], "/api/accounts/oauth/")
        self.assertEqual(cookie["max-age"], 900)
        self.assertTrue(cookie["secure"])

    @override_settings(DEBUG=True)
    def test_the_pending_cookie_is_not_secure_in_debug(self) -> None:
        cookie = self._callback(code="c", state=self._start()).cookies[PENDING_COOKIE]
        self.assertFalse(cookie["secure"])

    def test_a_linked_account_gets_no_pending_cookie(self) -> None:
        self._link(self.user)
        response = self._callback(code="c", state=self._start())
        self.assertNotIn(PENDING_COOKIE, response.cookies)

    def test_a_matching_verified_email_signs_nobody_in(self) -> None:
        # Decision 13: an Account owns an identity only by linking it, so the
        # matching email goes to sign-up, and no session is minted for anyone.
        User.objects.create_user(GOOGLE_EMAIL, "pw-gee-1")
        response = self._callback("google", code="g", state=self._start("google"))
        self._assert_refused(response, "/signup/complete")
        self.assertFalse(LinkedIdentity.objects.exists())
        self.assertEqual(User.objects.filter(email=GOOGLE_EMAIL).count(), 1)

    def test_a_provider_failure_lands_on_login(self) -> None:
        self._link(self.user)
        self.network.replies[("POST", DISCORD_TOKEN_URL)] = http_error(
            DISCORD_TOKEN_URL
        )
        response = self._callback(code="c", state=self._start())
        self._assert_refused(response, "/login?error=provider&provider=discord")

    def test_a_cancel_lands_on_login(self) -> None:
        self._link(self.user)
        response = self._callback(error="access_denied", state=self._start())
        self._assert_refused(response, "/login?error=cancelled&provider=discord")

    def test_a_signed_in_start_signs_in_the_linked_account_not_the_caller(
        self,
    ) -> None:
        self._link(self.other)
        self.browser.force_authenticate(self.user)
        state = self._start()
        nonce = self.browser.cookies[NONCE_COOKIE].value
        self.browser.force_authenticate(None)  # also drops the client's cookies
        self.browser.cookies[NONCE_COOKIE] = nonce
        response = self._callback(code="c", state=state)
        self.assertEqual(response["Location"], "/")
        client = APIClient()
        client.cookies[REFRESH_COOKIE_NAME] = response.cookies[
            REFRESH_COOKIE_NAME
        ].value
        access = client.post(reverse("api_token_refresh")).json()["data"]["access"]
        me = APIClient().get(
            reverse("api_accounts_me"), HTTP_AUTHORIZATION=f"Bearer {access}"
        )
        self.assertEqual(me.json()["data"]["email"], self.other.email)


# --- Steam (UX-03b, #645) --------------------------------------------------

STEAM_CALLBACK = "http://testserver/api/accounts/oauth/steam/callback/"


@with_providers
@override_settings(STEAM_LINKING=True, STEAM_WEB_API_KEY="")
class _SteamCallback(_Base):
    """The whole round trip: start, Steam's redirect back, the callback.

    Run for ``link`` and ``signin`` (#647), like ``_HostileCallback``.
    """

    __test__ = False
    PURPOSE = ""
    FAILURE_PATH = ""
    SUCCESS = ""

    def setUp(self) -> None:
        super().setUp()
        self.network.replies.update(steam_replies())
        self.browser = self.api
        self.links_before: list[tuple[int, str, str]] = []

    def _links(self) -> list[tuple[int, str, str]]:
        return list(LinkedIdentity.objects.values_list("user", "provider", "uid"))

    def _return_to(self) -> str:
        """Start a Steam round trip; the ``openid.return_to`` Steam is sent to."""
        response = self.browser.post(
            start_url("steam"), {"purpose": self.PURPOSE}, format="json"
        )
        assert response.status_code == 200, response.content
        query = parse_qs(urlsplit(response.json()["data"]["url"]).query)
        return query["openid.return_to"][0]

    def _callback(self, params: dict[str, str]) -> Any:
        return self.browser.get(callback_url("steam"), params)

    def _assert_refused(self, response: Any, code: str = "provider") -> None:
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"], f"{self.FAILURE_PATH}?error={code}&provider=steam"
        )
        self.assertEqual(self._links(), self.links_before)
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)

    def test_steam_is_listed(self) -> None:
        data = APIClient().get(PROVIDERS_URL).json()["data"]
        self.assertEqual(data[-1], {"id": "steam", "name": "Steam"})

    def test_the_return_to_is_our_callback_with_the_state(self) -> None:
        return_to = self._return_to()
        self.assertTrue(return_to.startswith(f"{STEAM_CALLBACK}?state="))

    def test_the_right_answer_succeeds(self) -> None:
        # The control for the refusals below: only their one change differs.
        response = self._callback(steam_params(self._return_to()))
        self.assertEqual(response["Location"], self.SUCCESS)

    # hostile inputs, one condition each

    def test_cancel_is_cancelled(self) -> None:
        params = steam_params(self._return_to())
        params = {
            "state": params["state"],
            "openid.ns": params["openid.ns"],
            "openid.mode": "cancel",
        }
        self._assert_refused(self._callback(params), "cancelled")

    def test_a_foreign_op_endpoint_is_refused(self) -> None:
        params = steam_params(
            self._return_to(), op_endpoint="https://evil.example/openid/login"
        )
        self._assert_refused(self._callback(params))

    def test_a_return_to_on_another_host_is_refused(self) -> None:
        return_to = self._return_to()
        evil = return_to.replace("http://testserver/", "https://evil.example/")
        params = steam_params(return_to, return_to=evil)
        self._assert_refused(self._callback(params))

    def test_a_return_to_past_our_callback_path_is_refused(self) -> None:
        return_to = self._return_to()
        longer = return_to.replace("/callback/?", "/callback/anything?")
        self.assertNotEqual(longer, return_to)
        params = steam_params(return_to, return_to=longer)
        self._assert_refused(self._callback(params))

    def test_a_signed_list_without_the_return_to_is_refused(self) -> None:
        params = steam_params(
            self._return_to(),
            signed="signed,op_endpoint,claimed_id,identity,response_nonce",
        )
        self._assert_refused(self._callback(params))

    def test_no_signed_list_is_refused(self) -> None:
        params = steam_params(self._return_to())
        del params["openid.signed"]
        self._assert_refused(self._callback(params))

    def test_a_16_digit_claimed_id_is_refused(self) -> None:
        claimed = f"https://steamcommunity.com/openid/id/{STEAM_ID[:-1]}"
        params = steam_params(self._return_to(), claimed_id=claimed)
        self._assert_refused(self._callback(params))

    def test_a_claimed_id_on_another_host_is_refused(self) -> None:
        claimed = f"https://evil.example/openid/id/{STEAM_ID}"
        params = steam_params(self._return_to(), claimed_id=claimed)
        self._assert_refused(self._callback(params))

    def test_is_valid_false_is_refused(self) -> None:
        self.network.replies.update(steam_replies(is_valid="false"))
        self._assert_refused(self._callback(steam_params(self._return_to())))

    @override_settings(STEAM_LINKING=False)
    def test_steam_switched_off_is_404(self) -> None:
        response = self.api.get(callback_url("steam"), {"state": "s"})
        self.assertEqual(response.status_code, 404)


class SteamCallbackTests(_SteamCallback):
    __test__ = True
    PURPOSE = "link"
    FAILURE_PATH = "/account"
    SUCCESS = "/account?linked=steam"

    def test_links_the_steam_id(self) -> None:
        response = self._callback(steam_params(self._return_to()))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/account?linked=steam")
        link = LinkedIdentity.objects.get()
        self.assertEqual(
            (link.user, link.provider, link.uid, link.display_name),
            (self.user, "steam", STEAM_ID, STEAM_ID),
        )
        check = self.network.calls[-1]
        self.assertEqual((check["method"], check["url"]), ("POST", STEAM_LOGIN_URL))
        self.assertEqual(check["data"]["openid.mode"], "check_authentication")
        self.assertNotIn("state", check["data"])

    @override_settings(STEAM_WEB_API_KEY="test-steam-key")
    def test_links_with_the_persona_name(self) -> None:
        self.network.replies[("GET", steam_summaries_url())] = persona("Gabe")
        self._callback(steam_params(self._return_to()))
        self.assertEqual(LinkedIdentity.objects.get().display_name, "Gabe")

    @override_settings(STEAM_WEB_API_KEY="test-steam-key")
    def test_a_persona_failure_still_links_with_the_steam_id(self) -> None:
        self.network.replies[("GET", steam_summaries_url())] = http_error(
            steam_summaries_url(), 500
        )
        response = self._callback(steam_params(self._return_to()))
        self.assertEqual(response["Location"], "/account?linked=steam")
        self.assertEqual(LinkedIdentity.objects.get().display_name, STEAM_ID)


class SteamSigninCallbackTests(_SteamCallback):
    """Steam sign-in; the SteamID64 is linked to ``self.user`` up front."""

    __test__ = True
    PURPOSE = "signin"
    FAILURE_PATH = "/login"
    SUCCESS = "/"

    def setUp(self) -> None:
        super().setUp()
        self.browser = APIClient()
        LinkedIdentity.objects.create(user=self.user, provider="steam", uid=STEAM_ID)
        self.links_before = self._links()

    def test_signs_in_with_a_refresh_cookie(self) -> None:
        response = self._callback(steam_params(self._return_to()))
        self.assertEqual(response["Location"], "/")
        self.assertIn(REFRESH_COOKIE_NAME, response.cookies)


# --- links -----------------------------------------------------------------


class LinksTests(_Base):
    def test_lists_only_your_own_links_in_provider_order(self) -> None:
        LinkedIdentity.objects.create(
            user=self.user, provider="google", uid="g", display_name="Gee"
        )
        LinkedIdentity.objects.create(
            user=self.user, provider="discord", uid="d", display_name="Dee"
        )
        LinkedIdentity.objects.create(
            user=self.other, provider="steam", uid="s", display_name="Ess"
        )
        response = self.api.get(LINKS_URL)
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(
            [(row["provider"], row["display_name"]) for row in data],
            [("discord", "Dee"), ("google", "Gee")],
        )
        self.assertEqual(set(data[0]), {"provider", "display_name", "linked_at"})

    def test_the_other_account_sees_only_its_own(self) -> None:
        LinkedIdentity.objects.create(user=self.user, provider="discord", uid="d")
        other = APIClient()
        other.force_authenticate(self.other)
        self.assertEqual(other.get(LINKS_URL).json()["data"], [])

    def test_steam_sorts_after_google(self) -> None:
        for provider in ("steam", "google", "discord"):
            LinkedIdentity.objects.create(user=self.user, provider=provider, uid="x")
        data = self.api.get(LINKS_URL).json()["data"]
        self.assertEqual(
            [row["provider"] for row in data], ["discord", "google", "steam"]
        )

    def test_links_need_a_signed_in_account(self) -> None:
        self.assertEqual(APIClient().get(LINKS_URL).status_code, 401)
        self.assertEqual(APIClient().delete(link_url("discord")).status_code, 401)

    def test_unlink(self) -> None:
        LinkedIdentity.objects.create(user=self.user, provider="discord", uid="d")
        response = self.api.delete(link_url("discord"))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(LinkedIdentity.objects.exists())

    def test_unlinking_a_provider_you_have_not_linked_is_404(self) -> None:
        LinkedIdentity.objects.create(user=self.other, provider="discord", uid="d")
        response = self.api.delete(link_url("discord"))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(_codes(response), ["not_found"])
        self.assertTrue(LinkedIdentity.objects.filter(user=self.other).exists())

    def test_unlinking_an_unknown_provider_is_404(self) -> None:
        response = self.api.delete(link_url("myspace"))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(_codes(response), ["not_found"])

    def test_unlinking_the_last_sign_in_method_is_409(self) -> None:
        # #648: no usable password and the only link.
        self.user.set_unusable_password()
        self.user.save()
        self.api.force_authenticate(self.user)
        LinkedIdentity.objects.create(user=self.user, provider="steam", uid="s")
        response = self.api.delete(link_url("steam"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["errors"],
            [
                {
                    "code": "last_sign_in_method",
                    "message": "Set a password or link another account before "
                    "unlinking Steam.",
                    "field": None,
                }
            ],
        )
        self.assertTrue(LinkedIdentity.objects.filter(user=self.user).exists())


@pytest.mark.parametrize("name", ["discord", "google"])
def test_callback_url_is_the_documented_redirect_uri(name: str) -> None:
    assert callback_url(name) == f"/api/accounts/oauth/{name}/callback/"
