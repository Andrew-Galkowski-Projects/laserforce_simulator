from __future__ import annotations

from django.db import models


class LobbyBlock(models.Model):
    """An address that may not list or join a lobby. Deleting the row lets it back in.

    Only a keyed hash of the address is kept. The names are the lobby's when it was
    blocked, to tell the rows apart.
    """

    digest = models.CharField(max_length=64, unique=True, editable=False)
    name = models.CharField("lobby", max_length=64)
    hosted_by = models.CharField("host", max_length=16, blank=True)
    created_at = models.DateTimeField("blocked at", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.hosted_by or 'dedicated server'})"
