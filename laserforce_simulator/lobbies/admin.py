from __future__ import annotations

from django.contrib import admin
from django.http import HttpRequest

from .models import LobbyBlock


@admin.register(LobbyBlock)
class LobbyBlockAdmin(admin.ModelAdmin):
    """The blocked hosts. Delete one to let it back in; a block is made on ``/lobbies``."""

    list_display = ("name", "hosted_by", "created_at")
    readonly_fields = ("name", "hosted_by", "created_at")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False
