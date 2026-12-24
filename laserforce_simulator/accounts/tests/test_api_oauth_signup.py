"""UX-03e (#648, spec #643): sign-up through a provider.

The sign-in callback signs an unlinked identity into the ``oauth_pending``
cookie (``test_api_oauth.py``). ``GET oauth/pending/`` reads it back for the
setup screen, and ``POST oauth/complete/`` binds ``ProviderSignupForm`` and
makes the Account from it. Both are anonymous, through ``APIClient``.

The hostile cookies (none, tampered, expired) are one fixture each, and each
must leave no Account behind and the Invite use unspent.
"""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any
from unittest import mock

from django.core import signing
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import forms
from accounts.forms import (
    EXPIRED_INVITE_MESSAGE,
    INVALID_INVITE_MESSAGE,
    WRONG_EMAIL_INVITE_MESSAGE,
)
from accounts.models import (
    USERNAME_INVALID_MESSAGE,
    USERNAME_TAKEN_MESSAGE,
    Invite,
    InviteRedemption,
    LinkedIdentity,
    User,
)
from accounts.oauth_flow import PENDING_COOKIE, STATE_SALT, set_pending_cookie
from accounts.providers import ProviderIdentity
from accounts.token_api_views import REFRESH_COOKIE_NAME

PENDING_URL = reverse("api_accounts_oauth_pending")
COMPLETE_URL = reverse("api_accounts_oauth_complete")
EXPIRED_MESSAGE = (
    "That sign-in took too long or was started in another browser. Try again."
)

DISCORD = ProviderIdentity(
    provider="discord",
    uid="80351110224678912",
    display_name="Nelly",
    email="nelly@example.com",
)
STEAM = ProviderIdentity(
    provider="steam", uid="76561197960435530", display_name="Gabe", email=None
)


def pending_token(identity: ProviderIdentity = DISCORD) -> str:
    """The cookie value the callback would set for ``identity``."""
    response = HttpResponse()
    set_pending_cookie(response, identity)
    return response.cookies[PENDING_COOKIE].value


def _errors(response: Any) -> list[dict[str, Any]]:
    return response.json()["errors"]


class _Base(TestCase):
    def setUp(self) -> None:
        self.browser = APIClient()
        self.invite = Invite.objects.create()
        self.users_before = User.objects.count()

    def _pend(self, identity: ProviderIdentity = DISCORD) -> None:
        self.browser.cookies[PENDING_COOKIE] = pending_token(identity)

    def _assert_expired(self, response: Any) -> None:
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            _errors(response),
            [{"code": "expired", "message": EXPIRED_MESSAGE, "field": None}],
        )
        self._assert_nothing_created()

    def _assert_nothing_created(self) -> None:
        self.assertEqual(User.objects.count(), self.users_before)
        self.assertFalse(LinkedIdentity.objects.exists())
        self.assertFalse(InviteRedemption.objects.exists())
        self.invite.refresh_from_db()
        self.assertEqual(self.invite.use_count, 0)


# --- pending ----------------------------------------------------------------


class PendingTests(_Base):
    def test_names_the_provider_and_prefills_the_email(self) -> None:
        self._pend()
        response = self.browser.get(PENDING_URL)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json()["data"],
            {
                "provider": "discord",
                "display_name": "Nelly",
                "email": "nelly@example.com",
            },
        )

    def test_steam_has_no_email(self) -> None:
        self._pend(STEAM)
        data = self.browser.get(PENDING_URL).json()["data"]
        self.assertEqual(data["provider"], "steam")
        self.assertIsNone(data["email"])

    def test_reading_it_writes_nothing(self) -> None:
        self._pend()
        self.browser.get(PENDING_URL)
        self._assert_nothing_created()


class _HostilePending(_Base):
    """One fixture per hostile cookie; run against ``pending`` and ``complete``."""

    __test__ = False

    def _send(self) -> Any:
        raise NotImplementedError

    def test_no_cookie_is_expired(self) -> None:
        self._assert_expired(self._send())

    def test_a_tampered_cookie_is_expired(self) -> None:
        token = pending_token()
        self.browser.cookies[PENDING_COOKIE] = token[:-1] + (
            "A" if token[-1] != "A" else "B"
        )
        self._assert_expired(self._send())

    def test_a_cookie_older_than_fifteen_minutes_is_expired(self) -> None:
        self._pend()
        later = time.time() + 901
        with mock.patch("django.core.signing.time.time", return_value=later):
            response = self._send()
        self._assert_expired(response)

    def test_a_token_signed_for_another_purpose_is_expired(self) -> None:
        self.browser.cookies[PENDING_COOKIE] = signing.dumps(
            {"provider": "discord", "uid": "1", "display_name": "x", "email": None},
            salt=STATE_SALT,
        )
        self._assert_expired(self._send())


class PendingHostileTests(_HostilePending):
    __test__ = True

    def _send(self) -> Any:
        return self.browser.get(PENDING_URL)

    def test_a_cookie_just_inside_fifteen_minutes_is_read(self) -> None:
        self._pend()
        later = time.time() + 890
        with mock.patch("django.core.signing.time.time", return_value=later):
            response = self._send()
        self.assertEqual(response.status_code, 200)


# --- the form ---------------------------------------------------------------


class ProviderSignupFormTests(TestCase):
    """The form refuses a taken Username itself; the race guard only backs it."""

    def test_a_taken_username_is_a_form_error(self) -> None:
        User.objects.create_user("bob@example.com", username="Bob")
        form = forms.ProviderSignupForm(
            data={
                "username": "bob",
                "email": "new@example.com",
                "invite": Invite.objects.create().code,
            },
            provider_label="Discord",
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["username"], [USERNAME_TAKEN_MESSAGE])


# --- complete ---------------------------------------------------------------


class _Complete(_Base):
    def _body(self, **overrides: str) -> dict[str, str]:
        body = {
            "username": "nelly_k",
            "email": "nelly@example.com",
            "invite": self.invite.code,
        }
        body.update(overrides)
        return body

    def _complete(self, **overrides: str) -> Any:
        return self.browser.post(COMPLETE_URL, self._body(**overrides), format="json")

    def _field_errors(self, response: Any, field: str) -> list[tuple[str, str]]:
        return [
            (e["code"], e["message"]) for e in _errors(response) if e["field"] == field
        ]

    def _assert_refused(self, response: Any, status: int = 400) -> None:
        self.assertEqual(response.status_code, status, response.content)
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)
        self._assert_nothing_created()


class CompleteHostileTests(_HostilePending, _Complete):
    __test__ = True

    def _send(self) -> Any:
        return self._complete()

    def test_an_expired_cookie_leaves_a_valid_form_unspent(self) -> None:
        # The form is good; only the cookie is missing.
        response = self._complete()
        self._assert_expired(response)
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)


class CompleteTests(_Complete):
    def setUp(self) -> None:
        super().setUp()
        self._pend()

    def test_makes_the_account_and_signs_it_in(self) -> None:
        response = self._complete()
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        user = User.objects.get(email="nelly@example.com")
        self.assertEqual(data["id"], user.pk)
        self.assertEqual(data["username"], "nelly_k")
        self.assertIs(data["has_password"], False)
        self.assertFalse(user.has_usable_password())
        link = LinkedIdentity.objects.get()
        self.assertEqual(
            (link.user, link.provider, link.uid, link.display_name),
            (user, "discord", DISCORD.uid, "Nelly"),
        )
        self.assertEqual(InviteRedemption.objects.get().user, user)
        self.invite.refresh_from_db()
        self.assertEqual(self.invite.use_count, 1)

    def test_the_refresh_cookie_refreshes_into_the_new_account(self) -> None:
        response = self._complete()
        cookie = response.cookies[REFRESH_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["path"], "/api/token/")
        client = APIClient()
        client.cookies[REFRESH_COOKIE_NAME] = cookie.value
        refreshed = client.post(reverse("api_token_refresh"))
        self.assertEqual(refreshed.status_code, 200, refreshed.content)
        access = refreshed.json()["data"]["access"]
        me = APIClient().get(
            reverse("api_accounts_me"), HTTP_AUTHORIZATION=f"Bearer {access}"
        )
        self.assertEqual(me.json()["data"]["email"], "nelly@example.com")

    def test_the_pending_cookie_is_deleted(self) -> None:
        cookie = self._complete().cookies[PENDING_COOKIE]
        self.assertEqual(cookie.value, "")
        self.assertEqual(cookie["path"], "/api/accounts/oauth/")

    def test_the_typed_email_is_used_not_the_providers(self) -> None:
        response = self._complete(email="other@example.com")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(User.objects.filter(email="other@example.com").exists())

    def test_steam_signs_up_with_a_typed_email(self) -> None:
        self._pend(STEAM)
        response = self._complete(email="gabe@example.com")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(LinkedIdentity.objects.get().provider, "steam")

    def test_a_refused_form_keeps_the_pending_cookie(self) -> None:
        response = self._complete(username="")
        self._assert_refused(response)
        self.assertNotIn(PENDING_COOKIE, response.cookies)

    # the email

    def test_a_taken_email_regardless_of_case_is_email_taken(self) -> None:
        User.objects.create_user("NELLY@example.com", "pw-nelly-1")
        self.users_before = User.objects.count()
        response = self._complete()
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "email"),
            [
                (
                    "email_taken",
                    "An Account with this email already exists. Sign in with it "
                    "and link Discord under Account.",
                )
            ],
        )

    def test_the_email_taken_message_names_the_provider(self) -> None:
        self._pend(STEAM)
        User.objects.create_user("gabe@example.com", "pw-gabe-1")
        self.users_before = User.objects.count()
        response = self._complete(email="gabe@example.com")
        self.assertIn(
            "link Steam under Account", response.json()["errors"][0]["message"]
        )

    def test_an_email_race_is_400_not_500(self) -> None:
        # Nelly's row lands behind the form check, so only the email's unique
        # constraint refuses; that IntegrityError is the form's email_taken.
        User.objects.create_user("nelly@example.com", "pw-nelly-1")
        self.users_before = User.objects.count()
        with mock.patch.object(
            forms, "clean_email_value", side_effect=lambda email, taken: email
        ):
            response = self._complete()
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "email"),
            [
                (
                    "email_taken",
                    "An Account with this email already exists. Sign in with it "
                    "and link Discord under Account.",
                )
            ],
        )

    def test_email_is_required(self) -> None:
        response = self._complete(email="")
        self._assert_refused(response)
        self.assertEqual(
            [code for code, _ in self._field_errors(response, "email")], ["required"]
        )

    # the username (#646's rules)

    def test_a_taken_username_regardless_of_case_is_refused(self) -> None:
        User.objects.create_user("bob@example.com", username="Bob")
        self.users_before = User.objects.count()
        response = self._complete(username="bob")
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "username"),
            [("unique", USERNAME_TAKEN_MESSAGE)],
        )

    def test_malformed_usernames_are_refused(self) -> None:
        for label, bad in {"a space": "bo b", "2": "bo", "31": "b" * 31}.items():
            with self.subTest(fixture=label):
                response = self._complete(username=bad)
                self._assert_refused(response)
                self.assertEqual(
                    self._field_errors(response, "username"),
                    [("invalid", USERNAME_INVALID_MESSAGE)],
                )

    def test_a_username_race_is_400_not_500(self) -> None:
        # Bob's row lands behind the form check, so only the constraint refuses.
        User.objects.create_user("bob@example.com", username="Bob")
        self.users_before = User.objects.count()
        with mock.patch.object(forms, "clean_username_value", side_effect=lambda u: u):
            response = self._complete(username="bob")
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "username"),
            [("unique", USERNAME_TAKEN_MESSAGE)],
        )

    # the Invite (RegisterForm's checks and messages)

    def test_an_unknown_invite_is_invalid(self) -> None:
        response = self._complete(invite="nope")
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "invite"),
            [("invalid", INVALID_INVITE_MESSAGE)],
        )

    def test_a_missing_invite_is_required_with_registers_message(self) -> None:
        response = self._complete(invite="")
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "invite"),
            [("required", "An invite code is required to register.")],
        )

    def test_an_expired_invite_is_expired(self) -> None:
        Invite.objects.filter(pk=self.invite.pk).update(
            expires_at=timezone.now() - timedelta(days=1)
        )
        response = self._complete()
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "invite"),
            [("expired", EXPIRED_INVITE_MESSAGE)],
        )

    def test_an_invite_for_another_email_is_wrong_email(self) -> None:
        Invite.objects.filter(pk=self.invite.pk).update(email="someone@example.com")
        response = self._complete()
        self._assert_refused(response)
        self.assertEqual(
            self._field_errors(response, "invite"),
            [("wrong_email", WRONG_EMAIL_INVITE_MESSAGE)],
        )

    def test_an_invite_used_up_since_pending_is_refused(self) -> None:
        Invite.objects.filter(pk=self.invite.pk).update(use_count=1, max_uses=1)
        response = self._complete()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.objects.count(), self.users_before)
        self.assertFalse(LinkedIdentity.objects.exists())
        self.assertEqual(
            self._field_errors(response, "invite"),
            [("invalid", INVALID_INVITE_MESSAGE)],
        )

    def test_the_last_use_spent_behind_the_form_check_is_refused(self) -> None:
        # The use goes between the form check and the save: only the
        # conditional increment can refuse, and the Account rolls back.
        invite = self.invite
        Invite.objects.filter(pk=invite.pk).update(use_count=1, max_uses=1)
        with mock.patch.object(forms, "clean_invite_code", return_value=invite):
            response = self._complete()
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            self._field_errors(response, "invite"),
            [("invalid", INVALID_INVITE_MESSAGE)],
        )
        self.assertEqual(User.objects.count(), self.users_before)
        self.assertFalse(LinkedIdentity.objects.exists())
        self.assertFalse(InviteRedemption.objects.exists())

    # the identity

    def test_an_identity_linked_elsewhere_since_the_callback_is_409(self) -> None:
        other = User.objects.create_user("other@example.com", "pw-other-1")
        LinkedIdentity.objects.create(user=other, provider="discord", uid=DISCORD.uid)
        self.users_before = User.objects.count()
        response = self._complete()
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(
            _errors(response),
            [
                {
                    "code": "linked_elsewhere",
                    "message": "That Discord account is already linked to another "
                    "Account.",
                    "field": None,
                }
            ],
        )
        self.assertNotIn(REFRESH_COOKIE_NAME, response.cookies)
        self.assertEqual(User.objects.count(), self.users_before)
        self.assertEqual(LinkedIdentity.objects.get().user, other)
        self.assertFalse(InviteRedemption.objects.exists())
        self.invite.refresh_from_db()
        self.assertEqual(self.invite.use_count, 0)
