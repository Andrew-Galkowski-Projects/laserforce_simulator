"""ANG-01g — the Accounts API (spec #199, ticket #200).

``GET /api/accounts/me/``, ``POST /api/accounts/register/``,
``POST /api/accounts/me/password/`` and ``PUT`` / ``DELETE
/api/accounts/me/self-insert/``. Exercised at the HTTP seam through an
``APIClient`` force-logged-in as the shared Account ("A"); "B" is a second
Account whose rows must be invisible.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from accounts import forms
from accounts.api_views import save_or_form_error
from accounts.forms import RegisterForm
from desktop_app.notice import set_notice
from laserforce_simulator.api.exceptions import EnvelopeValidationError
from accounts.models import (
    USERNAME_INVALID_MESSAGE,
    USERNAME_TAKEN_MESSAGE,
    Invite,
)
from accounts.models import User as UserModel
from conftest import get_shared_manager
from teams.models import Player, Team

User = get_user_model()

ME_URL = reverse("api_accounts_me")


class _Base(TestCase):
    def setUp(self) -> None:
        self.user = get_shared_manager()
        self.api = APIClient()
        self.api.force_login(self.user)

    def _managed_player(
        self, name: str = "Mine", manager: UserModel | None = None
    ) -> Player:
        team = Team.objects.create(name=f"{name} Team", manager=manager or self.user)
        return Player.objects.create(team=team, name=name)


class MeTests(_Base):
    def test_me_without_self_insert(self) -> None:
        response = self.api.get(ME_URL)
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        # DESK-01 added `desktop` / `desktop_notice` (Hosted: false / null),
        # DESK-04 `desktop_version` (Hosted: null).
        self.assertEqual(
            set(data),
            {
                "id",
                "email",
                "date_joined",
                "is_staff",
                "self_insert",
                "desktop",
                "desktop_notice",
                "desktop_version",
                # UX-03 (#646).
                "username",
                "has_password",
            },
        )
        self.assertEqual(data["id"], self.user.pk)
        self.assertEqual(data["email"], self.user.email)
        self.assertFalse(data["is_staff"])
        self.assertIsNone(data["self_insert"])

    def test_me_username_is_null_until_set(self) -> None:
        self.assertIsNone(self.api.get(ME_URL).json()["data"]["username"])
        self.user.username = "Shared_1"
        self.user.save()
        self.assertEqual(self.api.get(ME_URL).json()["data"]["username"], "Shared_1")

    def test_me_has_password_follows_a_usable_password(self) -> None:
        self.assertIs(self.api.get(ME_URL).json()["data"]["has_password"], True)
        self.user.set_unusable_password()
        self.user.save()
        self.api.force_login(self.user)
        self.assertIs(self.api.get(ME_URL).json()["data"]["has_password"], False)

    def test_hosted_me_is_not_desktop_and_has_no_notice(self) -> None:
        data = self.api.get(ME_URL).json()["data"]
        self.assertIs(data["desktop"], False)
        self.assertIsNone(data["desktop_notice"])

    @override_settings(DESKTOP_APP=True)
    def test_desktop_me_says_desktop(self) -> None:
        data = self.api.get(ME_URL).json()["data"]
        self.assertIs(data["desktop"], True)
        self.assertIsNone(data["desktop_notice"])

    @override_settings(DESKTOP_APP=True)
    def test_desktop_me_carries_the_reset_notice(self) -> None:
        set_notice("Your saved data could not be upgraded.")
        self.addCleanup(set_notice, None)
        data = self.api.get(ME_URL).json()["data"]
        self.assertEqual(
            data["desktop_notice"], "Your saved data could not be upgraded."
        )

    def test_hosted_me_has_no_desktop_version(self) -> None:
        self.assertIsNone(self.api.get(ME_URL).json()["data"]["desktop_version"])

    def test_desktop_me_labels_the_build(self) -> None:
        sha = "abc1234def5678abc1234def5678abc1234def56"
        cases = [
            ({"version": "0.1.0", "channel": "release", "sha": sha}, "v0.1.0"),
            ({"version": None, "channel": "latest", "sha": sha}, "latest abc1234"),
            ({"version": None, "channel": "dev", "sha": sha}, "dev abc1234"),
            ({"version": None, "channel": "dev", "sha": None}, "dev"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "build_info.json"
            for info, label in cases:
                path.write_text(json.dumps({**info, "built": "2026-11-02"}))
                with (
                    self.subTest(label=label),
                    override_settings(DESKTOP_APP=True, DESKTOP_BUILD_INFO=path),
                ):
                    data = self.api.get(ME_URL).json()["data"]
                    self.assertEqual(data["desktop_version"], label)

    @override_settings(DESKTOP_APP=True, DESKTOP_BUILD_INFO=None)
    def test_desktop_me_without_a_build_record_is_dev(self) -> None:
        self.assertEqual(self.api.get(ME_URL).json()["data"]["desktop_version"], "dev")

    def test_hosted_me_never_shows_a_notice(self) -> None:
        set_notice("stray")
        self.addCleanup(set_notice, None)
        self.assertIsNone(self.api.get(ME_URL).json()["data"]["desktop_notice"])

    def test_me_with_self_insert_is_full_player(self) -> None:
        player = self._managed_player()
        self.user.self_insert = player
        self.user.save()
        data = self.api.get(ME_URL).json()["data"]
        self.assertEqual(data["self_insert"]["id"], player.pk)
        self.assertEqual(data["self_insert"]["name"], "Mine")
        self.assertEqual(data["self_insert"]["team"], player.team_id)
        self.assertIn("preferred_roles", data["self_insert"])

    def test_drifted_self_insert_reads_null(self) -> None:
        player = self._managed_player()
        self.user.self_insert = player
        self.user.save()
        Team.objects.filter(pk=player.team_id).update(manager=None)
        data = self.api.get(ME_URL).json()["data"]
        self.assertIsNone(data["self_insert"])


REGISTER_URL = reverse("api_accounts_register")
_GOOD_PASSWORD = "Sturdy-Passw0rd-42"


def _register_body(email: str = "new@example.com", **overrides: str) -> dict[str, str]:
    body = {
        "email": email,
        "username": "newbie",
        "password1": _GOOD_PASSWORD,
        "password2": _GOOD_PASSWORD,
        "invite": Invite.objects.create().code,
    }
    body.update(overrides)
    return body


def _field_errors(response: Any, field: str) -> list[str]:
    return [e["message"] for e in response.json()["errors"] if e["field"] == field]


# UX-03 (#646) - the Username fixtures the spec names.
_MALFORMED_USERNAMES = {"a space": "bo b", "2 chars": "bo", "31 chars": "b" * 31}
_VALID_USERNAME = "Bob_the-1"


@contextmanager
def _username_check_misses() -> Iterator[None]:
    """UX-03e - the race: the form's check, and the ModelForm's constraint
    validation, are made to miss the clashing row, so only the database's
    ``user_username_ci_unique`` can refuse it."""
    with (
        mock.patch.object(
            forms,
            "clean_username_value",
            side_effect=lambda username, account=None: username,
        ),
        mock.patch.object(UserModel, "validate_constraints"),
    ):
        yield


# Django's own message for the email field's ``unique=True``, which Register
# has always shown for an exact duplicate.
_EMAIL_TAKEN_MESSAGE = "User with this Email address already exists."


@contextmanager
def _email_check_misses() -> Iterator[None]:
    """The email race: the form's check and the ModelForm's unique check miss
    the clashing row, so only the database's unique constraint refuses it."""
    with (
        mock.patch.object(
            forms, "clean_email_value", side_effect=lambda email, taken: email
        ),
        mock.patch.object(UserModel, "validate_unique"),
    ):
        yield


def _email_errors(response: Any) -> list[tuple[str, str]]:
    return [
        (e["code"], e["message"])
        for e in response.json()["errors"]
        if e["field"] == "email"
    ]


def _username_errors(response: Any) -> list[dict[str, Any]]:
    return [e for e in response.json()["errors"] if e["field"] == "username"]


class RegisterUsernameTests(TestCase):
    """UX-03 (#646) - register asks for a required Username."""

    def setUp(self) -> None:
        self.api = APIClient()

    def test_a_username_race_is_400_not_500(self) -> None:
        # UX-03e: Bob's row lands behind the form check (made to miss it), so
        # only the constraint refuses; that IntegrityError is the form's 400.
        User.objects.create_user("bob@example.com", username="Bob")
        with _username_check_misses():
            response = self.api.post(
                REGISTER_URL, _register_body(username="bob"), format="json"
            )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            [(e["code"], e["message"]) for e in _username_errors(response)],
            [("unique", USERNAME_TAKEN_MESSAGE)],
        )
        self.assertFalse(User.objects.filter(email="new@example.com").exists())
        self.assertEqual(Invite.objects.get().use_count, 0)

    def test_register_stores_the_username(self) -> None:
        body = _register_body(username=_VALID_USERNAME)
        response = self.api.post(REGISTER_URL, body, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["data"]["username"], _VALID_USERNAME)
        user = User.objects.get(email="new@example.com")
        self.assertEqual(user.username, _VALID_USERNAME)

    def test_missing_username_is_400_required(self) -> None:
        body = _register_body()
        del body["username"]
        response = self.api.post(REGISTER_URL, body, format="json")
        self.assertEqual(response.status_code, 400)
        codes = [
            e["code"] for e in response.json()["errors"] if e["field"] == "username"
        ]
        self.assertEqual(codes, ["required"])
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_username_taken_regardless_of_case_is_refused(self) -> None:
        User.objects.create_user("bob@example.com", username="Bob")
        response = self.api.post(
            REGISTER_URL, _register_body(username="bob"), format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(_field_errors(response, "username"), [USERNAME_TAKEN_MESSAGE])
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_malformed_usernames_are_refused_with_one_message(self) -> None:
        for label, bad in _MALFORMED_USERNAMES.items():
            with self.subTest(fixture=label):
                response = self.api.post(
                    REGISTER_URL, _register_body(username=bad), format="json"
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    _field_errors(response, "username"), [USERNAME_INVALID_MESSAGE]
                )
        self.assertFalse(User.objects.filter(email="new@example.com").exists())


class RegisterTests(TestCase):
    def setUp(self) -> None:
        self.api = APIClient()

    def test_register_creates_account_and_does_not_log_in(self) -> None:
        response = self.api.post(REGISTER_URL, _register_body(), format="json")
        self.assertEqual(response.status_code, 201)
        data = response.json()["data"]
        new_user = User.objects.get(email="new@example.com")
        self.assertEqual(data["id"], new_user.pk)
        self.assertEqual(data["email"], "new@example.com")
        self.assertIsNone(data["self_insert"])
        self.assertTrue(new_user.check_password(_GOOD_PASSWORD))
        # ADR-0041: still anonymous, so 401 (was 403).
        self.assertEqual(self.api.get(ME_URL).status_code, 401)

    def test_duplicate_email_is_400_on_email(self) -> None:
        User.objects.create_user("new@example.com", "whatever-pass-1")
        response = self.api.post(REGISTER_URL, _register_body(), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", [e["field"] for e in response.json()["errors"]])

    def test_duplicate_email_creates_no_second_account(self) -> None:
        User.objects.create_user("new@example.com", "whatever-pass-1")
        self.api.post(REGISTER_URL, _register_body(), format="json")
        self.assertEqual(User.objects.filter(email="new@example.com").count(), 1)

    def test_duplicate_email_keeps_djangos_unique_message(self) -> None:
        User.objects.create_user("new@example.com", "whatever-pass-1")
        response = self.api.post(REGISTER_URL, _register_body(), format="json")
        self.assertEqual(_email_errors(response), [("unique", _EMAIL_TAKEN_MESSAGE)])

    def test_a_taken_email_regardless_of_case_is_refused(self) -> None:
        # UX-03 review: RegisterForm refuses it as ProviderSignupForm does.
        User.objects.create_user("NEW@example.com", "whatever-pass-1")
        response = self.api.post(REGISTER_URL, _register_body(), format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(_email_errors(response), [("unique", _EMAIL_TAKEN_MESSAGE)])
        self.assertEqual(
            User.objects.filter(email__iexact="new@example.com").count(), 1
        )

    def test_an_email_race_is_400_not_500(self) -> None:
        # The clashing row is behind the form check and Django's unique check,
        # so only the email's unique constraint refuses.
        User.objects.create_user("new@example.com", "whatever-pass-1")
        with _email_check_misses():
            response = self.api.post(REGISTER_URL, _register_body(), format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(_email_errors(response), [("unique", _EMAIL_TAKEN_MESSAGE)])
        self.assertEqual(User.objects.filter(email="new@example.com").count(), 1)
        self.assertEqual(Invite.objects.get().use_count, 0)

    def test_the_last_invite_use_spent_behind_the_form_check_is_400(self) -> None:
        # The use goes between the form check and the save: only the
        # conditional increment refuses, as on oauth/complete/.
        body = _register_body()
        invite = Invite.objects.get(code=body["invite"])
        Invite.objects.filter(pk=invite.pk).update(use_count=1, max_uses=1)
        with mock.patch.object(forms, "clean_invite_code", return_value=invite):
            response = self.api.post(REGISTER_URL, body, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            [
                (e["code"], e["message"])
                for e in response.json()["errors"]
                if e["field"] == "invite"
            ],
            [("invalid", forms.INVALID_INVITE_MESSAGE)],
        )
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_mismatched_passwords_is_400_on_password2(self) -> None:
        body = _register_body(password2="Different-Passw0rd-42")
        response = self.api.post(REGISTER_URL, body, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password2", [e["field"] for e in response.json()["errors"]])
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_mismatched_passwords_message_matches_register_form(self) -> None:
        body = _register_body(password2="Different-Passw0rd-42")
        form = RegisterForm(data=body)
        self.assertFalse(form.is_valid())
        expected = form.errors["password2"]
        response = self.api.post(REGISTER_URL, body, format="json")
        messages = [
            e["message"] for e in response.json()["errors"] if e["field"] == "password2"
        ]
        self.assertEqual(messages, list(expected))

    def test_weak_password_is_400(self) -> None:
        body = _register_body(password1="123", password2="123")
        response = self.api.post(REGISTER_URL, body, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_non_object_body_is_400_parse_error(self) -> None:
        response = self.api.post(REGISTER_URL, ["nope"], format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["errors"][0]["code"], "parse_error")

    def test_logged_in_caller_keeps_own_session(self) -> None:
        me = get_shared_manager()
        self.api.force_login(me)
        response = self.api.post(REGISTER_URL, _register_body(), format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.api.get(ME_URL).json()["data"]["id"], me.pk)


class PatchMeUsernameTests(TestCase):
    """UX-03 (#646) - ``PATCH /api/accounts/me/`` binds ``UsernameForm``."""

    def setUp(self) -> None:
        self.user = User.objects.create_user("me@example.com", "pw-Me-12345")
        self.api = APIClient()
        self.api.force_login(self.user)

    def _patch(self, body: Any) -> Any:
        return self.api.patch(ME_URL, body, format="json")

    def test_setting_a_username_is_200_me(self) -> None:
        response = self._patch({"username": _VALID_USERNAME})
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["username"], _VALID_USERNAME)
        self.assertEqual(data["email"], "me@example.com")
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, _VALID_USERNAME)

    def test_changing_only_the_case_of_your_own_name_is_allowed(self) -> None:
        self.user.username = "bob"
        self.user.save()
        response = self._patch({"username": "Bob"})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "Bob")

    def test_a_name_taken_regardless_of_case_is_400(self) -> None:
        User.objects.create_user("bob@example.com", username="Bob")
        response = self._patch({"username": "bob"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(_field_errors(response, "username"), [USERNAME_TAKEN_MESSAGE])
        self.user.refresh_from_db()
        self.assertIsNone(self.user.username)

    def test_malformed_usernames_are_400(self) -> None:
        for label, bad in _MALFORMED_USERNAMES.items():
            with self.subTest(fixture=label):
                response = self._patch({"username": bad})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    _field_errors(response, "username"), [USERNAME_INVALID_MESSAGE]
                )
        self.user.refresh_from_db()
        self.assertIsNone(self.user.username)

    def test_username_is_required(self) -> None:
        self.user.username = "Keeper"
        self.user.save()
        for body in ({}, {"username": ""}):
            with self.subTest(body=body):
                response = self._patch(body)
                self.assertEqual(response.status_code, 400)
                codes = [
                    e["code"]
                    for e in response.json()["errors"]
                    if e["field"] == "username"
                ]
                self.assertEqual(codes, ["required"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "Keeper")

    def test_patch_changes_nothing_but_the_username(self) -> None:
        response = self._patch({"username": "Solo", "email": "evil@example.com"})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "me@example.com")

    def test_anonymous_patch_is_401(self) -> None:
        response = APIClient().patch(ME_URL, {"username": "Ghost"}, format="json")
        self.assertEqual(response.status_code, 401)

    def test_a_username_race_is_400_not_500(self) -> None:
        # UX-03e: the clashing row is behind the form check.
        User.objects.create_user("bob@example.com", username="Bob")
        with _username_check_misses():
            response = self._patch({"username": "bob"})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            [(e["code"], e["message"]) for e in _username_errors(response)],
            [("unique", USERNAME_TAKEN_MESSAGE)],
        )
        self.user.refresh_from_db()
        self.assertIsNone(self.user.username)


PASSWORD_URL = reverse("api_accounts_password")
_OLD_PASSWORD = "Original-Passw0rd-1"
_NEW_PASSWORD = "Brand-New-Passw0rd-2"


class PasswordChangeTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user("pw@example.com", _OLD_PASSWORD)
        self.api = APIClient()
        self.api.force_login(self.user)

    def _body(self, old: str = _OLD_PASSWORD, **overrides: str) -> dict[str, str]:
        body = {
            "old_password": old,
            "new_password1": _NEW_PASSWORD,
            "new_password2": _NEW_PASSWORD,
        }
        body.update(overrides)
        return body

    def test_change_is_204_and_session_survives(self) -> None:
        response = self.api.post(PASSWORD_URL, self._body(), format="json")
        self.assertEqual(response.status_code, 204)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(_NEW_PASSWORD))
        self.assertEqual(self.api.get(ME_URL).status_code, 200)

    def test_wrong_old_password_is_400(self) -> None:
        response = self.api.post(
            PASSWORD_URL, self._body(old="not-the-password"), format="json"
        )
        self.assertEqual(response.status_code, 400)
        fields = [e["field"] for e in response.json()["errors"]]
        self.assertIn("old_password", fields)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(_OLD_PASSWORD))

    def test_mismatched_new_passwords_is_400(self) -> None:
        body = self._body(new_password2="Other-Passw0rd-3")
        response = self.api.post(PASSWORD_URL, body, format="json")
        self.assertEqual(response.status_code, 400)
        fields = [e["field"] for e in response.json()["errors"]]
        self.assertIn("new_password2", fields)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(_OLD_PASSWORD))

    def test_weak_new_password_is_400_and_old_password_still_works(self) -> None:
        body = self._body(new_password1="123", new_password2="123")
        response = self.api.post(PASSWORD_URL, body, format="json")
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(_OLD_PASSWORD))
        self.assertFalse(self.user.check_password("123"))


class SaveOrFormErrorTests(TestCase):
    """UX-03e - only an IntegrityError on a now-taken Username or email, or
    ``InviteUsedUp``, becomes the form's 400."""

    def _clash(self) -> None:
        raise IntegrityError("some other constraint")

    def _form(self, **overrides: str) -> RegisterForm:
        """A valid ``RegisterForm``; clashing rows are made after it is checked."""
        form = RegisterForm(data=_register_body(**overrides))
        self.assertTrue(form.is_valid(), form.errors)
        return form

    def test_another_integrity_error_is_raised_as_it_is(self) -> None:
        with self.assertRaises(IntegrityError):
            save_or_form_error(self._form(), self._clash)

    def test_a_taken_username_is_the_forms_400(self) -> None:
        form = self._form(username="bob")
        User.objects.create_user("bob@example.com", username="Bob")
        with self.assertRaises(EnvelopeValidationError) as caught:
            save_or_form_error(form, self._clash)
        self.assertEqual(
            caught.exception.errors,
            [
                {
                    "code": "unique",
                    "message": USERNAME_TAKEN_MESSAGE,
                    "field": "username",
                }
            ],
        )

    def test_an_email_taken_in_another_case_is_the_forms_400(self) -> None:
        form = self._form()
        User.objects.create_user("NEW@example.com")
        with self.assertRaises(EnvelopeValidationError) as caught:
            save_or_form_error(form, self._clash)
        self.assertEqual(
            caught.exception.errors,
            [{"code": "unique", "message": _EMAIL_TAKEN_MESSAGE, "field": "email"}],
        )

    def test_invite_used_up_is_invalid_on_invite(self) -> None:
        def used_up() -> None:
            raise forms.InviteUsedUp

        with self.assertRaises(EnvelopeValidationError) as caught:
            save_or_form_error(self._form(), used_up)
        self.assertEqual(
            caught.exception.errors,
            [
                {
                    "code": "invalid",
                    "message": forms.INVALID_INVITE_MESSAGE,
                    "field": "invite",
                }
            ],
        )

    def test_a_clean_save_returns_its_value(self) -> None:
        self.assertEqual(save_or_form_error(self._form(), lambda: 7), 7)


PASSWORD_SET_URL = reverse("api_accounts_password_set")


class PasswordSetTests(TestCase):
    """UX-03e (#648) - Set a password, for an Account made through a provider."""

    def setUp(self) -> None:
        self.user = User.objects.create_user("nopw@example.com")  # unusable
        self.api = APIClient()
        self.api.force_login(self.user)

    def _set(self, **overrides: str) -> Any:
        body = {"new_password1": _NEW_PASSWORD, "new_password2": _NEW_PASSWORD}
        body.update(overrides)
        return self.api.post(PASSWORD_SET_URL, body, format="json")

    def test_setting_a_password_is_204_and_session_survives(self) -> None:
        response = self._set()
        self.assertEqual(response.status_code, 204, response.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(_NEW_PASSWORD))
        self.assertIs(self.api.get(ME_URL).json()["data"]["has_password"], True)

    def test_an_account_with_a_password_is_409_has_password(self) -> None:
        self.user.set_password(_OLD_PASSWORD)
        self.user.save()
        self.api.force_login(self.user)
        response = self._set()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["errors"],
            [
                {
                    "code": "has_password",
                    "message": "This Account already has a password. "
                    "Use Change password.",
                    "field": None,
                }
            ],
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(_OLD_PASSWORD))

    def test_mismatched_passwords_are_400_on_new_password2(self) -> None:
        response = self._set(new_password2="Other-Passw0rd-3")
        self.assertEqual(response.status_code, 400)
        self.assertIn("new_password2", [e["field"] for e in response.json()["errors"]])
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())

    def test_a_weak_password_is_400(self) -> None:
        response = self._set(new_password1="123", new_password2="123")
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())

    def test_no_current_password_is_asked_for(self) -> None:
        self.assertEqual(
            list(forms.StyledSetPasswordForm(self.user).fields),
            ["new_password1", "new_password2"],
        )

    def test_house_labels(self) -> None:
        fields = forms.StyledSetPasswordForm(self.user).fields
        self.assertEqual(
            [fields[name].label for name in fields],
            ["New password", "Confirm new password"],
        )

    def test_anonymous_is_401(self) -> None:
        response = APIClient().post(PASSWORD_SET_URL, {}, format="json")
        self.assertEqual(response.status_code, 401)


SELF_INSERT_URL = reverse("api_accounts_self_insert")
_NOT_ELIGIBLE_MESSAGE = "Only a Player on a Team you manage can be your Self-insert."


class SelfInsertPutTests(_Base):
    def _put(self, body: object) -> Any:
        return self.api.put(SELF_INSERT_URL, body, format="json")

    def _assert_player_field_error(self, response: Any) -> None:
        self.assertEqual(response.status_code, 400)
        errors = response.json()["errors"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["field"], "player")

    def test_link_returns_me_with_self_insert(self) -> None:
        player = self._managed_player()
        response = self._put({"player": player.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["self_insert"]["id"], player.pk)
        self.user.refresh_from_db()
        self.assertEqual(self.user.self_insert_id, player.pk)

    def test_link_replaces_previous(self) -> None:
        first = self._managed_player("First")
        second = self._managed_player("Second")
        self._put({"player": first.pk})
        response = self._put({"player": second.pk})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.self_insert_id, second.pk)

    def test_relink_same_player_is_idempotent(self) -> None:
        player = self._managed_player()
        self._put({"player": player.pk})
        response = self._put({"player": player.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["self_insert"]["id"], player.pk)

    def test_missing_player_is_400_required(self) -> None:
        response = self._put({})
        self._assert_player_field_error(response)
        self.assertEqual(response.json()["errors"][0]["code"], "required")

    def test_string_integer_player_links(self) -> None:
        player = self._managed_player()
        response = self._put({"player": str(player.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["self_insert"]["id"], player.pk)
        self.user.refresh_from_db()
        self.assertEqual(self.user.self_insert_id, player.pk)

    def test_bool_player_is_400_invalid_even_when_a_player_has_that_id(
        self,
    ) -> None:
        self._managed_player()
        for bad in (True, False):
            with self.subTest(bad=bad):
                response = self._put({"player": bad})
                self._assert_player_field_error(response)
                self.assertEqual(response.json()["errors"][0]["code"], "invalid")
        self.user.refresh_from_db()
        self.assertIsNone(self.user.self_insert_id)

    def test_non_integer_player_is_400_invalid(self) -> None:
        for bad in ("abc", "", 1.5, True, False, None, [1]):
            with self.subTest(bad=bad):
                response = self._put({"player": bad})
                self._assert_player_field_error(response)
                self.assertEqual(response.json()["errors"][0]["code"], "invalid")

    def test_non_object_body_is_400_parse_error(self) -> None:
        response = self._put([1])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["errors"][0]["code"], "parse_error")

    def test_nonexistent_player_is_404(self) -> None:
        response = self._put({"player": 999999})
        self.assertEqual(response.status_code, 404)

    def test_cross_account_player_is_404_and_nothing_written(self) -> None:
        other = User.objects.create_user("b@example.com", "B-Passw0rd-xyz")
        theirs = self._managed_player("Theirs", manager=other)
        response = self._put({"player": theirs.pk})
        self.assertEqual(response.status_code, 404)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.self_insert_id)

    def test_unmanaged_player_is_400_not_eligible(self) -> None:
        team = Team.objects.create(name="Unmanaged Team")
        player = Player.objects.create(team=team, name="Loose")
        response = self._put({"player": player.pk})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["errors"],
            [{"code": "not_eligible", "message": _NOT_ELIGIBLE_MESSAGE, "field": None}],
        )
        self.user.refresh_from_db()
        self.assertIsNone(self.user.self_insert_id)

    def test_refused_unmanaged_link_keeps_the_existing_link(self) -> None:
        # ANG-08e (port of test_self_insert's HTML refusal case).
        mine = self._managed_player()
        self.assertEqual(self._put({"player": mine.pk}).status_code, 200)
        team = Team.objects.create(name="Unmanaged Team")
        loose = Player.objects.create(team=team, name="Loose")
        response = self._put({"player": loose.pk})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["errors"][0]["code"], "not_eligible")
        self.user.refresh_from_db()
        self.assertEqual(self.user.self_insert_id, mine.pk)

    def test_link_never_changes_player_team(self) -> None:
        player = self._managed_player()
        team_id = player.team_id
        self._put({"player": player.pk})
        player.refresh_from_db()
        self.assertEqual(player.team_id, team_id)

    def test_linking_takes_over_another_accounts_drifted_link(self) -> None:
        other = User.objects.create_user("b@example.com", "B-Passw0rd-xyz")
        player = self._managed_player()
        other.self_insert = player
        other.save()
        response = self._put({"player": player.pk})
        self.assertEqual(response.status_code, 200)
        other.refresh_from_db()
        self.assertIsNone(other.self_insert_id)
        self.user.refresh_from_db()
        self.assertEqual(self.user.self_insert_id, player.pk)


class SelfInsertDeleteTests(_Base):
    def test_delete_clears_link(self) -> None:
        player = self._managed_player()
        self.user.self_insert = player
        self.user.save()
        response = self.api.delete(SELF_INSERT_URL)
        self.assertEqual(response.status_code, 204)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.self_insert_id)
        self.assertTrue(Player.objects.filter(pk=player.pk).exists())

    def test_delete_leaves_another_accounts_link_untouched(self) -> None:
        # ANG-08e (port of test_self_insert's HTML unlink-isolation case).
        mine = self._managed_player()
        self.user.self_insert = mine
        self.user.save()
        other = User.objects.create_user("b@example.com", "B-Passw0rd-xyz")
        theirs = self._managed_player("Theirs", manager=other)
        other.self_insert = theirs
        other.save()
        response = self.api.delete(SELF_INSERT_URL)
        self.assertEqual(response.status_code, 204)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.self_insert_id)
        other.refresh_from_db()
        self.assertEqual(other.self_insert_id, theirs.pk)

    def test_delete_without_link_is_204(self) -> None:
        response = self.api.delete(SELF_INSERT_URL)
        self.assertEqual(response.status_code, 204)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.self_insert_id)

    def test_delete_clears_drifted_link(self) -> None:
        player = self._managed_player()
        self.user.self_insert = player
        self.user.save()
        Team.objects.filter(pk=player.team_id).update(manager=None)
        response = self.api.delete(SELF_INSERT_URL)
        self.assertEqual(response.status_code, 204)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.self_insert_id)


class AnonymousTests(TestCase):
    def test_authenticated_endpoints_are_401_not_authenticated(self) -> None:
        # ADR-0041: an anonymous /api/ request is 401 (was 403).
        api = APIClient()
        calls = [
            ("get", ME_URL),
            ("post", PASSWORD_URL),
            ("put", SELF_INSERT_URL),
            ("delete", SELF_INSERT_URL),
        ]
        for method, url in calls:
            with self.subTest(method=method, url=url):
                response = getattr(api, method)(url, {}, format="json")
                self.assertEqual(response.status_code, 401)
                errors = response.json()["errors"]
                self.assertEqual(errors[0]["code"], "not_authenticated")
