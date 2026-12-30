"""LIVE-09: whose a shared game's results are, saving them and reading them back.

A person on the game server is known by a *pass* the web app signed: an Account, or a
guest by the random id in their browser's cookie. Only a hash of that id is stored, so
the rows alone let nobody claim them. Signing up in the same browser moves a guest's
results to the new Account (owner, 2026-12-29).
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.crypto import salted_hmac

from .models import SharedGameRecord, SharedGameResult

if TYPE_CHECKING:
    from rest_framework.request import Request

GUEST_COOKIE = "lf_guest"
_COOKIE_PATH = "/api/"
_COOKIE_SECONDS = 400 * 24 * 3600  # the longest browsers keep one
_PASS_SALT = "matches.shared_results.pass"
#: A pass is asked for when the page opens and used again after a lost connection.
_PASS_SECONDS = 24 * 3600

#: ``{"account": <User pk>}`` or ``{"guest": <hash>}``.
Owner = dict[str, Any]


def _hash(guest_id: str) -> str:
    return salted_hmac("matches.shared_results.guest", guest_id).hexdigest()


def owner_of(request: HttpRequest | Request) -> Owner | None:
    """The Account, else the guest this browser is known as, else nobody."""
    if request.user.is_authenticated:
        return {"account": request.user.pk}
    guest_id = request.COOKIES.get(GUEST_COOKIE)
    return {"guest": _hash(guest_id)} if guest_id else None


def new_guest(response: HttpResponseBase) -> Owner:
    """Makes the browser that gets *response* a guest."""
    guest_id = secrets.token_urlsafe(32)
    response.set_cookie(
        GUEST_COOKIE,
        guest_id,
        max_age=_COOKIE_SECONDS,
        path=_COOKIE_PATH,
        # The refresh cookie's rule (accounts/token_api_views.py).
        secure=bool(settings.REFRESH_COOKIE_SECURE and not settings.DEBUG),
        httponly=True,
        samesite="Lax",
    )
    return {"guest": _hash(guest_id)}


def make_pass(owner: Owner) -> str:
    return signing.dumps(owner, salt=_PASS_SALT)


def read_pass(value: Any) -> Owner | None:
    """Whose pass *value* is. A bad or old one is nobody's: they play unsaved."""
    try:
        return signing.loads(str(value), salt=_PASS_SALT, max_age=_PASS_SECONDS)
    except signing.BadSignature:
        return None


def save_shared_game(record: Mapping[str, Any]) -> None:
    """Saves what ``SharedGame.record`` returns."""
    from django.contrib.auth import get_user_model

    results = record["results"]
    ids = [r["owner"]["account"] for r in results if "account" in r["owner"]]
    # An Account deleted during the game has no results to keep.
    accounts = set(
        get_user_model().objects.filter(pk__in=ids).values_list("pk", flat=True)
    )
    with transaction.atomic():
        game = SharedGameRecord.objects.create(**record["game"])
        SharedGameResult.objects.bulk_create(
            SharedGameResult(
                game=game,
                account_id=r["owner"].get("account"),
                guest=r["owner"].get("guest", ""),
                **{k: v for k, v in r.items() if k != "owner"},
            )
            for r in results
            if "account" not in r["owner"] or r["owner"]["account"] in accounts
        )


def results_of(owner: Owner | None) -> QuerySet[SharedGameResult]:
    """Newest first."""
    rows = SharedGameResult.objects.select_related("game").order_by("-game_id", "-id")
    if owner is None:
        return rows.none()
    if "account" in owner:
        return rows.filter(account_id=owner["account"])
    return rows.filter(guest=owner["guest"])


def claim_guest_results(request: HttpRequest | Request, user: Any) -> int:
    """Moves what this browser's guest played to *user*, a new Account."""
    guest_id = request.COOKIES.get(GUEST_COOKIE)
    if not guest_id:
        return 0
    mine = SharedGameResult.objects.filter(guest=_hash(guest_id))
    return mine.update(account=user, guest="")
