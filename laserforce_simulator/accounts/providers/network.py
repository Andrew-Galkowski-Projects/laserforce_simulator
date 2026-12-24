"""UX-03 - ``http_json``, the only function in the provider layer that touches
the network. Tests replace it (``accounts/tests/provider_fakes.py``).

Provider modules call it as ``network.http_json(...)`` so the replacement is
seen.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

TIMEOUT_SECONDS = 10


def _key_values(text: str) -> dict[str, str]:
    """OpenID 2.0 key-value form: one ``key:value`` per line."""
    pairs = (line.split(":", 1) for line in text.splitlines() if ":" in line)
    return {key: value for key, value in pairs}


def http_json(
    method: str,
    url: str,
    *,
    data: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """One request; ``data`` goes form-encoded. Returns the reply as a dict.

    A JSON reply must be an object. Any other content type is read as
    key-value lines (Steam's ``check_authentication``). Raises
    ``urllib.error.HTTPError`` on a 4xx / 5xx, another ``OSError`` when the
    host cannot be reached or times out, and ``ValueError`` on a bad body.
    """
    body = urllib.parse.urlencode(data).encode("ascii") if data is not None else None
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={"User-Agent": "LaserforceSimulator", **(headers or {})},
    )
    # urllib sends a body as application/x-www-form-urlencoded by itself.
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        content_type = response.headers.get("Content-Type", "")
        text = response.read().decode("utf-8")
    if "json" not in content_type:
        return _key_values(text)
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object.")
    return parsed
