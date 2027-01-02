"""The one place that decides where a joiner and a host are told to send.

Today each is given the other's own address. With a relay, both would be given the
relay's here, ``via`` would be ``"relay"``, and nothing else would change.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from .fields import Endpoint


class Introduction(NamedTuple):
    for_joiner: dict[str, Any]
    for_host: dict[str, Any]


def introduce(
    host: Endpoint, host_lan: Endpoint | None, joiner: Endpoint
) -> Introduction:
    # Two games in one home have one public address, and many home routers will not
    # send a packet to it back inside.
    same_home = host_lan is not None and host.address == joiner.address
    reached_at = host_lan if same_home and host_lan else host
    return Introduction(
        for_joiner={"via": "direct", **reached_at.as_dict()},
        for_host=joiner.as_dict(),
    )
