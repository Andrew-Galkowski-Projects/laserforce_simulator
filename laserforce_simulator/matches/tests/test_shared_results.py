"""LIVE-09: whose a shared game's results are, and ``/api/shared-games/``."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import Invite, User
from accounts.oauth_flow import set_pending_cookie
from accounts.providers import ProviderIdentity
from django.http import HttpResponse
from matches import shared_results
from matches.models import SharedGameRecord, SharedGameResult
from matches.shared_results import (
    GUEST_COOKIE,
    Owner,
    make_pass,
    read_pass,
    save_shared_game,
)

RESULTS_URL = reverse("api_shared_games")
PASS_URL = reverse("api_shared_games_pass")


def _record(*owners: Owner) -> dict[str, Any]:
    return {
        "game": {
            "team_red_name": "Comets",
            "team_blue_name": "Vipers",
            "arena_map_name": "Hall",
            "red_points": 9000,
            "blue_points": 7000,
            "finished": True,
        },
        "results": [
            {
                "owner": owner,
                "name": "Ann",
                "player_name": "Ace",
                "side": "red",
                "role": "scout",
                "seconds": 900,
                "points": 4200,
                "tags": 40,
                "shots_missed": 10,
                "times_tagged": 12,
            }
            for owner in owners
        ],
    }


class SharedResultsTests(TestCase):
    def setUp(self) -> None:
        self.browser = APIClient()
        self.user = User.objects.create_user("ann@example.com", "Sturdy-Passw0rd-42")

    def _pass(self) -> Owner:
        response = self.browser.post(PASS_URL)
        self.assertEqual(response.status_code, 200)
        owner = read_pass(response.json()["data"]["pass"])
        assert owner is not None
        return owner

    def _results(self) -> list[dict[str, Any]]:
        response = self.browser.get(RESULTS_URL)
        self.assertEqual(response.status_code, 200)
        return response.json()["data"]

    def _register(self) -> User:
        body = {
            "email": "new@example.com",
            "username": "newbie",
            "password1": "Sturdy-Passw0rd-42",
            "password2": "Sturdy-Passw0rd-42",
            "invite": Invite.objects.create().code,
        }
        response = self.browser.post(reverse("api_accounts_register"), body)
        self.assertEqual(response.status_code, 201, response.content)
        return User.objects.get(email="new@example.com")

    def test_a_guest_is_the_same_guest_the_next_time(self) -> None:
        first = self._pass()
        cookie = self.browser.cookies[GUEST_COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertNotIn(cookie.value, str(first))
        self.assertEqual(self._pass(), first)

    def test_an_account_is_itself_and_gets_no_guest_cookie(self) -> None:
        self.browser.force_login(self.user)
        self.assertEqual(self._pass(), {"account": self.user.pk})
        self.assertNotIn(GUEST_COOKIE, self.browser.cookies)

    def test_a_forged_or_old_pass_is_nobodys(self) -> None:
        self.assertIsNone(read_pass("made up"))
        mine = make_pass({"account": 1})
        with patch.object(shared_results, "_PASS_SECONDS", -1):
            self.assertIsNone(read_pass(mine))

    def test_everyone_sees_only_their_own(self) -> None:
        guest = self._pass()
        save_shared_game(_record(guest, {"account": self.user.pk}, {"guest": "x"}))
        [mine] = self._results()
        self.assertEqual(
            (mine["team_red_name"], mine["player_name"], mine["points"]),
            ("Comets", "Ace", 4200),
        )
        self.browser.force_login(self.user)
        [theirs] = self._results()
        self.assertNotEqual(theirs["id"], mine["id"])
        self.assertEqual(APIClient().get(RESULTS_URL).json()["data"], [])

    def test_a_deleted_account_does_not_stop_the_others(self) -> None:
        save_shared_game(_record({"account": 987654}, {"guest": "x"}))
        self.assertEqual(SharedGameRecord.objects.count(), 1)
        self.assertEqual(SharedGameResult.objects.get().guest, "x")

    def test_signing_up_takes_the_guests_results_along(self) -> None:
        save_shared_game(_record(self._pass(), {"guest": "x"}))
        user = self._register()
        result = SharedGameResult.objects.get(account=user)
        self.assertEqual(result.guest, "")
        self.assertEqual(self._results(), [])
        self.browser.force_login(user)
        self.assertEqual(len(self._results()), 1)
        self.assertEqual(SharedGameResult.objects.filter(guest="x").count(), 1)

    def test_signing_up_without_having_played_takes_nothing(self) -> None:
        save_shared_game(_record({"guest": "x"}))
        user = self._register()
        self.assertFalse(SharedGameResult.objects.filter(account=user).exists())

    def test_a_new_username_takes_nothing(self) -> None:
        """A later change to an Account is no sign-up: someone else may have played."""
        save_shared_game(_record(self._pass()))
        self.browser.force_login(self.user)
        response = self.browser.patch(reverse("api_accounts_me"), {"username": "annie"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(SharedGameResult.objects.get().account)

    def test_signing_up_through_a_provider_takes_them_too(self) -> None:
        save_shared_game(_record(self._pass()))
        pending = HttpResponse()
        set_pending_cookie(pending, ProviderIdentity("discord", "7", "Ann", None))
        self.browser.cookies.update(pending.cookies)
        body = {
            "email": "new@example.com",
            "username": "newbie",
            "invite": Invite.objects.create().code,
        }
        response = self.browser.post(reverse("api_accounts_oauth_complete"), body)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(SharedGameResult.objects.get().account.username, "newbie")
