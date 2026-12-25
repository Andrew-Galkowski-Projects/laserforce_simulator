"""UX-03b (#645, spec #643): Steam through OpenID 2.0.

``configured_providers``, ``authorization_url`` and ``fetch_identity`` through
their public names, with ``network.http_json`` replaced by ``FakeNetwork``.
Each hostile callback fails one condition alone: every other parameter is the
one Steam would send.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from accounts.providers import (
    ProviderError,
    ProviderIdentity,
    authorization_url,
    configured_providers,
    fetch_identity,
    provider_name,
)
from accounts.tests.provider_fakes import (
    FAKE_CREDENTIALS,
    STEAM_ID,
    STEAM_LOGIN_URL,
    http_error,
    install,
    persona,
    steam_params,
    steam_replies,
    steam_summaries_url,
)

REDIRECT = "https://lf.example/api/accounts/oauth/steam/callback/"
IDENTIFIER_SELECT = "http://specs.openid.net/auth/2.0/identifier_select"
OPENID_NS = "http://specs.openid.net/auth/2.0"


@pytest.fixture
def steam(settings: Any) -> Any:
    settings.DESKTOP_APP = False
    settings.STEAM_LINKING = True
    settings.STEAM_WEB_API_KEY = ""
    for name in FAKE_CREDENTIALS:
        setattr(settings, name, "")
    return settings


# --- configured_providers -------------------------------------------------


def test_steam_is_listed_when_linking_is_on(steam: Any) -> None:
    assert configured_providers() == ["steam"]


def test_steam_is_hidden_when_linking_is_off(steam: Any) -> None:
    steam.STEAM_LINKING = False
    assert configured_providers() == []


def test_steam_comes_after_discord_and_google(steam: Any) -> None:
    for name, value in FAKE_CREDENTIALS.items():
        setattr(steam, name, value)
    assert configured_providers() == ["discord", "google", "steam"]


def test_the_desktop_app_never_lists_steam(steam: Any) -> None:
    steam.DESKTOP_APP = True
    assert configured_providers() == []


def test_steam_display_name() -> None:
    assert provider_name("steam") == "Steam"


# --- authorization_url ----------------------------------------------------


def test_steam_authorization_url(steam: Any) -> None:
    parts = urlsplit(authorization_url("steam", "st-9", REDIRECT))
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == STEAM_LOGIN_URL
    assert parse_qs(parts.query) == {
        "openid.ns": ["http://specs.openid.net/auth/2.0"],
        "openid.mode": ["checkid_setup"],
        "openid.claimed_id": [IDENTIFIER_SELECT],
        "openid.identity": [IDENTIFIER_SELECT],
        "openid.realm": ["https://lf.example/"],
        "openid.return_to": [f"{REDIRECT}?state=st-9"],
    }


def test_the_realm_keeps_the_scheme_and_port(steam: Any) -> None:
    url = authorization_url("steam", "s", "http://127.0.0.1:8123/api/cb/")
    assert parse_qs(urlsplit(url).query)["openid.realm"] == ["http://127.0.0.1:8123/"]


# --- fetch_identity: success ------------------------------------------------

RETURN_TO = f"{REDIRECT}?state=st-9"


def test_steam_identity_without_a_key(
    steam: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = install(monkeypatch, steam_replies())
    identity = fetch_identity("steam", steam_params(RETURN_TO), REDIRECT)
    assert identity == ProviderIdentity(
        provider="steam", uid=STEAM_ID, display_name=STEAM_ID, email=None
    )
    assert fake.urls == [("POST", STEAM_LOGIN_URL)]


def test_check_authentication_posts_every_openid_param_back(
    steam: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = install(monkeypatch, steam_replies())
    params = steam_params(RETURN_TO)
    fetch_identity("steam", params, REDIRECT)
    sent = fake.calls[0]["data"]
    expected = {key: value for key, value in params.items() if key != "state"}
    expected["openid.mode"] = "check_authentication"
    assert sent == expected


# --- fetch_identity: the persona name ---------------------------------------


def _with_key(
    steam: Any, monkeypatch: pytest.MonkeyPatch, summaries: Any
) -> tuple[ProviderIdentity, list[tuple[str, str]]]:
    steam.STEAM_WEB_API_KEY = "test-steam-key"
    fake = install(monkeypatch, steam_replies(summaries=summaries))
    identity = fetch_identity("steam", steam_params(RETURN_TO), REDIRECT)
    return identity, fake.urls


def test_the_persona_name_with_a_key(
    steam: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity, urls = _with_key(steam, monkeypatch, persona("Gabe"))
    assert (identity.uid, identity.display_name) == (STEAM_ID, "Gabe")
    assert identity.email is None
    assert urls == [("POST", STEAM_LOGIN_URL), ("GET", steam_summaries_url())]


def test_a_long_persona_name_is_cut_to_the_column(
    steam: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity, _urls = _with_key(steam, monkeypatch, persona("x" * 300))
    assert identity.display_name == "x" * 255


@pytest.mark.parametrize(
    "summaries",
    [
        http_error(steam_summaries_url(), 403),
        OSError("down"),
        ValueError("bad body"),
        {},
        {"response": []},
        {"response": {"players": []}},
        {"response": {"players": ["nope"]}},
        {"response": {"players": [{"steamid": STEAM_ID}]}},
        {"response": {"players": [{"personaname": ""}]}},
        {"response": {"players": [{"personaname": 7}]}},
    ],
    ids=[
        "http-403",
        "unreachable",
        "bad-body",
        "no-response",
        "response-not-object",
        "no-players",
        "player-not-object",
        "no-personaname",
        "empty-personaname",
        "personaname-not-text",
    ],
)
def test_a_persona_failure_falls_back_to_the_steam_id(
    steam: Any, monkeypatch: pytest.MonkeyPatch, summaries: Any
) -> None:
    identity, _urls = _with_key(steam, monkeypatch, summaries)
    assert (identity.uid, identity.display_name) == (STEAM_ID, STEAM_ID)


# --- fetch_identity: hostile callbacks, one condition each ------------------


def _refused(
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, str],
    replies: Any = None,
) -> tuple[str, list[tuple[str, str]]]:
    fake = install(monkeypatch, steam_replies() if replies is None else replies)
    with pytest.raises(ProviderError) as caught:
        fetch_identity("steam", params, REDIRECT)
    return caught.value.code, fake.urls


def test_cancel_is_cancelled(steam: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    params = {"state": "st-9", "openid.ns": OPENID_NS, "openid.mode": "cancel"}
    assert _refused(monkeypatch, params) == ("cancelled", [])


@pytest.mark.parametrize("mode", ["setup_needed", "check_authentication", ""])
def test_a_mode_other_than_id_res_is_refused(
    steam: Any, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    params = steam_params(RETURN_TO, mode=mode)
    assert _refused(monkeypatch, params) == ("provider", [])


def test_no_mode_is_refused(steam: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    params = steam_params(RETURN_TO)
    del params["openid.mode"]
    assert _refused(monkeypatch, params) == ("provider", [])


def test_a_foreign_op_endpoint_is_refused(
    steam: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    params = steam_params(RETURN_TO, op_endpoint="https://evil.example/openid/login")
    assert _refused(monkeypatch, params) == ("provider", [])


@pytest.mark.parametrize(
    "return_to",
    [
        "https://evil.example/api/accounts/oauth/steam/callback/?state=st-9",
        "https://lf.example.evil.example/api/accounts/oauth/steam/callback/",
        "https://lf.example/api/accounts/oauth/google/callback/?state=st-9",
        "",
    ],
)
def test_a_return_to_that_is_not_our_callback_is_refused(
    steam: Any, monkeypatch: pytest.MonkeyPatch, return_to: str
) -> None:
    params = steam_params(RETURN_TO, return_to=return_to)
    assert _refused(monkeypatch, params) == ("provider", [])


@pytest.mark.parametrize(
    "return_to",
    [
        f"{REDIRECT}anything?state=st-9",
        f"{REDIRECT}?state=st-9".replace("callback/", "callback"),
        f"{REDIRECT}?other=st-9",
        REDIRECT,
        f"{REDIRECT}?",
    ],
    ids=["longer-path", "shorter-path", "no-state", "no-query", "empty-query"],
)
def test_a_return_to_must_be_exactly_our_callback_with_the_state(
    steam: Any, monkeypatch: pytest.MonkeyPatch, return_to: str
) -> None:
    params = steam_params(RETURN_TO, return_to=return_to)
    assert _refused(monkeypatch, params) == ("provider", [])


SIGNED_FIELDS = ["op_endpoint", "claimed_id", "identity", "return_to", "response_nonce"]


@pytest.mark.parametrize("missing", SIGNED_FIELDS)
def test_a_signed_list_lacking_a_required_field_is_refused(
    steam: Any, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    signed = steam_params(RETURN_TO)["openid.signed"].split(",")
    signed.remove(missing)
    params = steam_params(RETURN_TO, signed=",".join(signed))
    assert _refused(monkeypatch, params) == ("provider", [])


def test_no_signed_list_is_refused(steam: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    params = steam_params(RETURN_TO)
    del params["openid.signed"]
    assert _refused(monkeypatch, params) == ("provider", [])


def test_a_signed_field_is_matched_whole_not_as_a_substring(
    steam: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # "identity_x" holds "identity" as text but is not the field.
    signed = "signed,op_endpoint,claimed_id,identity_x,return_to,response_nonce"
    params = steam_params(RETURN_TO, signed=signed)
    assert _refused(monkeypatch, params) == ("provider", [])


@pytest.mark.parametrize(
    "claimed_id",
    [
        f"https://steamcommunity.com/openid/id/{STEAM_ID[:-1]}",  # 16 digits
        f"https://steamcommunity.com/openid/id/{STEAM_ID}1",  # 18 digits
        f"https://evil.example/openid/id/{STEAM_ID}",  # another host
        f"http://steamcommunity.com/openid/id/{STEAM_ID}",  # not https
        f"https://steamcommunity.com/openid/id/{STEAM_ID}/x",
        f"https://steamcommunity.com.evil.example/openid/id/{STEAM_ID}",
        "",
    ],
)
def test_a_bad_claimed_id_is_refused(
    steam: Any, monkeypatch: pytest.MonkeyPatch, claimed_id: str
) -> None:
    params = steam_params(RETURN_TO, claimed_id=claimed_id)
    assert _refused(monkeypatch, params) == ("provider", [])


def test_is_valid_false_is_refused(steam: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    params = steam_params(RETURN_TO)
    code, urls = _refused(monkeypatch, params, steam_replies(is_valid="false"))
    assert (code, urls) == ("provider", [("POST", STEAM_LOGIN_URL)])


def test_no_is_valid_is_refused(steam: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    replies = {("POST", STEAM_LOGIN_URL): {"ns": OPENID_NS}}
    code, _urls = _refused(monkeypatch, steam_params(RETURN_TO), replies)
    assert code == "provider"


@pytest.mark.parametrize(
    "failure", [http_error(STEAM_LOGIN_URL, 503), OSError("down"), ValueError("bad")]
)
def test_check_authentication_failing_is_refused(
    steam: Any, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    replies = {("POST", STEAM_LOGIN_URL): failure}
    code, _urls = _refused(monkeypatch, steam_params(RETURN_TO), replies)
    assert code == "provider"
