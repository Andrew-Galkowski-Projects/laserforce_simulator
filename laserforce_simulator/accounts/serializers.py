"""ANG-01g — the output-only ``me`` shape of the Accounts API."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from rest_framework import serializers

from desktop_app.build_info import load_build_info
from desktop_app.notice import current_notice
from teams.serializers import PlayerSerializer

from .models import LinkedIdentity, User
from .self_insert import get_self_insert


class LinkedIdentitySerializer(serializers.ModelSerializer):
    """UX-03 - one row of ``GET /api/accounts/links/``. ``uid`` stays private."""

    class Meta:
        model = LinkedIdentity
        fields = ["provider", "display_name", "linked_at"]
        read_only_fields = fields


class MeSerializer(serializers.ModelSerializer):
    """``{id, email, date_joined, is_staff, self_insert, desktop, desktop_notice,
    desktop_version, username, has_password}``.

    ``self_insert`` is the resolved link (``get_self_insert``) as full
    ``PlayerSerializer`` output, or ``None``; the raw column is never
    serialized, so a drifted link reads ``None``.

    DESK-01: ``desktop`` is ``settings.DESKTOP_APP`` (the SPA hides the Account
    screens when it is set) and ``desktop_notice`` the launcher's reset notice,
    always ``None`` on the Hosted deploy. DESK-04: ``desktop_version`` is the
    build's label (``BuildInfo.label``: ``v0.1.0``, ``latest abc1234``,
    ``dev``), ``None`` on the Hosted deploy.

    UX-03 (#646): ``username`` (the Username, or ``None``) and
    ``has_password`` (``has_usable_password()``; false for an Account made
    through a provider until it sets one).
    """

    self_insert = serializers.SerializerMethodField()
    desktop = serializers.SerializerMethodField()
    desktop_notice = serializers.SerializerMethodField()
    desktop_version = serializers.SerializerMethodField()
    has_password = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "date_joined",
            "is_staff",
            "self_insert",
            "desktop",
            "desktop_notice",
            "desktop_version",
            "username",
            "has_password",
        ]
        read_only_fields = fields

    def get_has_password(self, user: User) -> bool:
        return user.has_usable_password()

    def get_self_insert(self, user: User) -> dict[str, Any] | None:
        player = get_self_insert(user)
        return PlayerSerializer(player).data if player is not None else None

    def get_desktop(self, user: User) -> bool:
        return bool(settings.DESKTOP_APP)

    def get_desktop_notice(self, user: User) -> str | None:
        return current_notice() if settings.DESKTOP_APP else None

    def get_desktop_version(self, user: User) -> str | None:
        return load_build_info().label if settings.DESKTOP_APP else None
