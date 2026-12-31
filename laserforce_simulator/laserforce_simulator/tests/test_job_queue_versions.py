"""The installed Celery, kombu and redis-py must work together.

The suite runs every task eagerly, so it never touches Redis. A set of versions whose
worker could not start (kombu 5.7 beside redis-py 5.3) reached the live site that way.
"""

from kombu.transport import redis as redis_transport


def test_kombu_accepts_the_installed_redis_client() -> None:
    channel = object.__new__(redis_transport.Channel)
    channel.global_keyprefix = ""
    assert channel._get_client() is not None  # VersionMismatch when it is too old
