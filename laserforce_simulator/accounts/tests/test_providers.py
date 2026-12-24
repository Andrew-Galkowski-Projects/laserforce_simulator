"""UX-03a (spec #643): the provider layer, Discord and Google.

``configured_providers``, ``authorization_url`` and ``fetch_identity`` through
their public names, with ``network.http_json`` replaced by ``FakeNetwork``.
``http_json`` itself is checked against a local stand-in server, never a
provider.
"""

from __future__ import annotations

import http.server
import json
import socket
import threading
import urllib.error
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from accounts.providers import (
    ProviderError,
    ProviderIdentity,
    authorization_url,
    configured_providers,
    fetch_identity,
    network,
    provider_name,
)
from accounts.tests.provider_fakes import (
    DISCORD_ME_URL,
    DISCORD_TOKEN_URL,
    DISCORD_USER,
    FAKE_CREDENTIALS,
    GOOGLE_TOKEN_URL,
    GOOGLE_USER,
    GOOGLE_USERINFO_URL,
    discord_replies,
    google_replies,
    http_error,
    install,
)

REDIRECT = "https://lf.example/api/accounts/oauth/discord/callback/"


@pytest.fixture
def creds(settings: Any) -> Any:
    settings.DESKTOP_APP = False
    for name, value in FAKE_CREDENTIALS.items():
        setattr(settings, name, value)
    return settings


# --- configured_providers -------------------------------------------------


def test_both_configured_in_fixed_order(creds: Any) -> None:
    assert configured_providers() == ["discord", "google"]


def test_none_configured_by_default(settings: Any) -> None:
    for name in FAKE_CREDENTIALS:
        setattr(settings, name, "")
    assert configured_providers() == []


def test_a_discord_id_without_a_secret_is_hidden(creds: Any) -> None:
    creds.DISCORD_CLIENT_SECRET = ""
    assert configured_providers() == ["google"]


def test_a_discord_secret_without_an_id_is_hidden(creds: Any) -> None:
    creds.DISCORD_CLIENT_ID = ""
    assert configured_providers() == ["google"]


def test_a_google_id_without_a_secret_is_hidden(creds: Any) -> None:
    creds.GOOGLE_CLIENT_SECRET = ""
    assert configured_providers() == ["discord"]


def test_a_google_secret_without_an_id_is_hidden(creds: Any) -> None:
    creds.GOOGLE_CLIENT_ID = ""
    assert configured_providers() == ["discord"]


def test_the_desktop_app_has_none_even_with_every_credential(creds: Any) -> None:
    creds.DESKTOP_APP = True
    assert configured_providers() == []


def test_display_names() -> None:
    assert provider_name("discord") == "Discord"
    assert provider_name("google") == "Google"


# --- authorization_url ----------------------------------------------------


def _split(url: str) -> tuple[str, dict[str, list[str]]]:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}", parse_qs(parts.query)


def test_discord_authorization_url(creds: Any) -> None:
    base, query = _split(authorization_url("discord", "st-1", REDIRECT))
    assert base == "https://discord.com/oauth2/authorize"
    assert query == {
        "client_id": ["test-discord-id"],
        "redirect_uri": [REDIRECT],
        "response_type": ["code"],
        "scope": ["identify email"],
        "state": ["st-1"],
    }


def test_google_authorization_url(creds: Any) -> None:
    base, query = _split(authorization_url("google", "st-2", REDIRECT))
    assert base == "https://accounts.google.com/o/oauth2/v2/auth"
    assert query == {
        "client_id": ["test-google-id"],
        "redirect_uri": [REDIRECT],
        "response_type": ["code"],
        "scope": ["openid email profile"],
        "state": ["st-2"],
    }


def test_the_secret_never_goes_in_the_authorization_url(creds: Any) -> None:
    for provider in ("discord", "google"):
        assert "secret" not in authorization_url(provider, "s", REDIRECT)


# --- fetch_identity: Discord ------------------------------------------------


def test_discord_identity(creds: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install(monkeypatch, discord_replies())
    identity = fetch_identity("discord", {"code": "c-1", "state": "s"}, REDIRECT)
    assert identity == ProviderIdentity(
        provider="discord",
        uid="80351110224678912",
        display_name="Nelly",
        email="nelly@example.com",
    )
    token, me = fake.calls
    assert (token["method"], token["url"]) == ("POST", DISCORD_TOKEN_URL)
    assert token["data"] == {
        "grant_type": "authorization_code",
        "code": "c-1",
        "redirect_uri": REDIRECT,
        "client_id": "test-discord-id",
        "client_secret": "test-discord-secret",
    }
    assert (me["method"], me["url"]) == ("GET", DISCORD_ME_URL)
    assert me["headers"]["Authorization"] == "Bearer dc-token"


def test_discord_falls_back_to_the_username(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, discord_replies({**DISCORD_USER, "global_name": None}))
    assert fetch_identity("discord", {"code": "c"}, REDIRECT).display_name == "nelly"


def test_discord_unverified_email_is_dropped(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, discord_replies({**DISCORD_USER, "verified": False}))
    assert fetch_identity("discord", {"code": "c"}, REDIRECT).email is None


def test_discord_numeric_id_becomes_a_string(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, discord_replies({**DISCORD_USER, "id": 42}))
    assert fetch_identity("discord", {"code": "c"}, REDIRECT).uid == "42"


# --- fetch_identity: Google -------------------------------------------------


def test_google_identity(creds: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install(monkeypatch, google_replies())
    identity = fetch_identity("google", {"code": "g-1"}, REDIRECT)
    assert identity == ProviderIdentity(
        provider="google",
        uid="110169484474386276334",
        display_name="Gee Person",
        email="gee@example.com",
    )
    token, userinfo = fake.calls
    assert (token["method"], token["url"]) == ("POST", GOOGLE_TOKEN_URL)
    assert token["data"]["client_id"] == "test-google-id"
    assert token["data"]["client_secret"] == "test-google-secret"
    assert token["data"]["code"] == "g-1"
    assert (userinfo["method"], userinfo["url"]) == ("GET", GOOGLE_USERINFO_URL)
    assert userinfo["headers"]["Authorization"] == "Bearer gg-token"


def test_google_falls_back_to_the_email(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, google_replies({**GOOGLE_USER, "name": ""}))
    assert (
        fetch_identity("google", {"code": "c"}, REDIRECT).display_name
        == "gee@example.com"
    )


def test_google_unverified_email_is_dropped(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, google_replies({**GOOGLE_USER, "email_verified": False}))
    assert fetch_identity("google", {"code": "c"}, REDIRECT).email is None


def test_a_long_google_name_is_cut_to_the_column(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, google_replies({**GOOGLE_USER, "name": "x" * 300}))
    assert len(fetch_identity("google", {"code": "c"}, REDIRECT).display_name) == 255


def test_a_long_discord_name_is_cut_to_the_column(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, discord_replies({**DISCORD_USER, "global_name": "x" * 300}))
    assert len(fetch_identity("discord", {"code": "c"}, REDIRECT).display_name) == 255


# --- fetch_identity: failures ----------------------------------------------


@pytest.mark.parametrize("provider", ["discord", "google"])
def test_access_denied_is_cancelled_with_no_call(
    provider: str, creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = install(monkeypatch)
    with pytest.raises(ProviderError) as caught:
        fetch_identity(provider, {"error": "access_denied"}, REDIRECT)
    assert caught.value.code == "cancelled"
    assert fake.calls == []


def test_another_provider_error_is_provider(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch)
    with pytest.raises(ProviderError) as caught:
        fetch_identity("discord", {"error": "server_error"}, REDIRECT)
    assert caught.value.code == "provider"


def test_no_code_is_provider(creds: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install(monkeypatch)
    with pytest.raises(ProviderError) as caught:
        fetch_identity("discord", {}, REDIRECT)
    assert caught.value.code == "provider"
    assert fake.calls == []


def _provider_error(provider: str, replies: dict[tuple[str, str], Any]) -> str:
    with pytest.raises(ProviderError) as caught:
        fetch_identity(provider, {"code": "c"}, REDIRECT)
    return caught.value.code


def test_token_exchange_http_400_is_provider(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = discord_replies()
    replies[("POST", DISCORD_TOKEN_URL)] = http_error(DISCORD_TOKEN_URL)
    fake = install(monkeypatch, replies)
    assert _provider_error("discord", replies) == "provider"
    assert fake.urls == [("POST", DISCORD_TOKEN_URL)]


def test_unreachable_provider_is_provider(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = google_replies()
    replies[("POST", GOOGLE_TOKEN_URL)] = urllib.error.URLError("down")
    install(monkeypatch, replies)
    assert _provider_error("google", replies) == "provider"


def test_bad_json_is_provider(creds: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    replies = google_replies()
    replies[("POST", GOOGLE_TOKEN_URL)] = json.JSONDecodeError("bad", "x", 0)
    install(monkeypatch, replies)
    assert _provider_error("google", replies) == "provider"


def test_a_token_reply_with_no_access_token_is_provider(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = discord_replies()
    replies[("POST", DISCORD_TOKEN_URL)] = {"error": "invalid_grant"}
    install(monkeypatch, replies)
    assert _provider_error("discord", replies) == "provider"


def test_a_user_with_no_id_is_provider(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = {key: value for key, value in DISCORD_USER.items() if key != "id"}
    replies = discord_replies(user)
    install(monkeypatch, replies)
    assert _provider_error("discord", replies) == "provider"


@pytest.mark.parametrize("uid", ["", None, True, ["1"]])
def test_a_user_with_an_unusable_id_is_provider(
    uid: Any, creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = discord_replies({**DISCORD_USER, "id": uid})
    install(monkeypatch, replies)
    assert _provider_error("discord", replies) == "provider"


def test_a_userinfo_with_no_sub_is_provider(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = {key: value for key, value in GOOGLE_USER.items() if key != "sub"}
    replies = google_replies(user)
    install(monkeypatch, replies)
    assert _provider_error("google", replies) == "provider"


def test_a_userinfo_failure_is_provider(
    creds: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = google_replies()
    replies[("GET", GOOGLE_USERINFO_URL)] = http_error(GOOGLE_USERINFO_URL, 401)
    install(monkeypatch, replies)
    assert _provider_error("google", replies) == "provider"


# --- http_json against a local stand-in server ------------------------------


class _Recorder(http.server.BaseHTTPRequestHandler):
    seen: list[dict[str, Any]] = []
    reply: tuple[int, str, bytes] = (200, "application/json", b"{}")

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        _Recorder.seen.append(
            {
                "method": self.command,
                "path": self.path,
                "body": self.rfile.read(length).decode("utf-8"),
                "Content-Type": self.headers.get("Content-Type"),
                "Accept": self.headers.get("Accept"),
                "Authorization": self.headers.get("Authorization"),
                "User-Agent": self.headers.get("User-Agent"),
            }
        )
        status, content_type, body = _Recorder.reply
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _answer
    do_POST = _answer

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def server() -> Iterator[str]:
    _Recorder.seen = []
    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_http_json_posts_a_form_and_reads_json(server: str) -> None:
    _Recorder.reply = (200, "application/json", b'{"access_token": "t"}')
    body = network.http_json(
        "POST",
        f"{server}/token",
        data={"code": "a b", "grant_type": "authorization_code"},
        headers={"Accept": "application/json"},
    )
    assert body == {"access_token": "t"}
    [request] = _Recorder.seen
    assert request["method"] == "POST"
    assert request["path"] == "/token"
    assert request["Content-Type"] == "application/x-www-form-urlencoded"
    assert parse_qs(request["body"]) == {
        "code": ["a b"],
        "grant_type": ["authorization_code"],
    }
    assert request["Accept"] == "application/json"
    assert request["User-Agent"] == "LaserforceSimulator"


def test_http_json_gets_with_headers(server: str) -> None:
    _Recorder.reply = (200, "application/json; charset=utf-8", b'{"id": "1"}')
    body = network.http_json(
        "GET", f"{server}/me", headers={"Authorization": "Bearer t"}
    )
    assert body == {"id": "1"}
    [request] = _Recorder.seen
    assert (request["method"], request["Authorization"]) == ("GET", "Bearer t")
    assert request["body"] == ""


def test_http_json_parses_a_key_value_reply(server: str) -> None:
    # Steam's check_authentication answers text/plain key:value lines.
    _Recorder.reply = (
        200,
        "text/plain",
        b"ns:http://specs.openid.net/auth/2.0\nis_valid:true\n",
    )
    assert network.http_json("POST", f"{server}/openid", data={"a": "b"}) == {
        "ns": "http://specs.openid.net/auth/2.0",
        "is_valid": "true",
    }


def test_http_json_raises_on_an_http_error(server: str) -> None:
    _Recorder.reply = (400, "application/json", b'{"error": "invalid_grant"}')
    with pytest.raises(urllib.error.HTTPError):
        network.http_json("POST", f"{server}/token", data={})


def test_http_json_raises_on_bad_json(server: str) -> None:
    _Recorder.reply = (200, "application/json", b"not json")
    with pytest.raises(ValueError):
        network.http_json("GET", f"{server}/me")


def test_http_json_raises_on_a_json_list(server: str) -> None:
    _Recorder.reply = (200, "application/json", b"[1, 2]")
    with pytest.raises(ValueError):
        network.http_json("GET", f"{server}/me")


def test_http_json_raises_when_nothing_listens() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(OSError):
        network.http_json("GET", f"http://127.0.0.1:{port}/me")


def test_http_json_times_out_after_ten_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_urlopen(request: Any, timeout: float) -> Any:
        seen["timeout"] = timeout
        raise urllib.error.URLError("stop")

    monkeypatch.setattr(network.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(OSError):
        network.http_json("GET", "https://example.invalid/")
    assert seen["timeout"] == 10
