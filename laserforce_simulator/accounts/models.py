from __future__ import annotations

import secrets
from typing import Any

from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

USERNAME_TAKEN_MESSAGE = "That username is taken."
USERNAME_INVALID_MESSAGE = "Use 3 to 30 letters, digits, _ or -."
USERNAME_PATTERN = r"^[A-Za-z0-9_-]{3,30}$"


class UserManager(BaseUserManager):
    """UX-01 — email-keyed manager for the custom `User`.

    `AbstractUser`'s default manager is keyed on `username`, which this model
    drops. Both creators take `email` as the first positional argument.
    """

    use_in_migrations = True

    def _create_user(
        self, email: str, password: "str | None", **extra_fields: Any
    ) -> "User":
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(
        self, email: str, password: "str | None" = None, **extra_fields: Any
    ) -> "User":
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(
        self, email: str, password: "str | None" = None, **extra_fields: Any
    ) -> "User":
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """UX-01 — the **Account**. Email-first: `email` signs in.

    UX-03 (#646): `username` is the optional **Username** (GLOSSARY), the public
    name the header shows. It never signs anyone in (`USERNAME_FIELD` stays
    `email`), it is unique regardless of case, and Accounts made before UX-03
    keep NULL.

    NAMING: an Account becomes a row's **Manager** by way of the `manager` FK on
    each Ownership root. It is NEVER the **Owner** — that is the fictional boss
    of ADR-0026 (`OwnerEvaluation`, `owner_mood.py`), which has no login.
    """

    username = models.CharField(  # type: ignore[assignment]
        max_length=30,
        null=True,
        blank=True,
        validators=[
            RegexValidator(USERNAME_PATTERN, USERNAME_INVALID_MESSAGE, code="invalid")
        ],
    )
    email = models.EmailField("email address", unique=True)
    # UX-02 — the Account's Self-insert (GLOSSARY.md). A vanity *link* to an
    # existing Player: never moves, enrols or re-simulates it. SET_NULL so deleting
    # the Player (or its Team, which cascades the Player) just leaves no Self-insert.
    self_insert = models.OneToOneField(
        "teams.Player",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="self_insert_of",
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()  # type: ignore[assignment]

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                Lower("username"),
                name="user_username_ci_unique",
                violation_error_message=USERNAME_TAKEN_MESSAGE,
            ),
        ]

    def __str__(self) -> str:
        return self.email


def _new_invite_code() -> str:
    return secrets.token_urlsafe(16)


class Invite(models.Model):
    """A code that lets up to ``max_uses`` people register an Account, until
    ``expires_at`` (never, when blank).

    Registration is invite-only: ``RegisterForm`` refuses a missing, unknown,
    used-up or expired code, and an ``email``-locked invite for any other
    address. Staff create invites in Django admin, which shows the sign-up link.
    ``use_count`` only ever grows, so deleting an Account never gives a use back.
    """

    code = models.CharField(
        max_length=64, unique=True, default=_new_invite_code, editable=False
    )
    email = models.EmailField(
        blank=True, help_text="Optional: only this address may use the invite."
    )
    note = models.CharField(max_length=200, blank=True)
    max_uses = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="How many Accounts this invite can create.",
    )
    use_count = models.PositiveIntegerField(default=0, editable=False)
    expires_at = models.DateTimeField(
        null=True, blank=True, help_text="Optional: the link stops working after this."
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.email or self.note or self.code

    def clean(self) -> None:
        if self.email and self.max_uses > 1:
            raise ValidationError(
                {
                    "max_uses": "An email-locked invite can only be used once: "
                    "that address can register only one Account."
                }
            )

    @property
    def uses_left(self) -> int:
        return max(self.max_uses - self.use_count, 0)

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= timezone.now()

    @property
    def is_redeemable(self) -> bool:
        return self.uses_left > 0 and not self.is_expired


class HostKey(models.Model):
    """IMPORT-13 - a key a game server sends this Account's matches with.

    It opens ``POST /api/match-files/`` and nothing else, and the rounds belong to
    ``user``. Only the key's digest is stored (``accounts.host_keys`` makes and
    checks keys). Deleting the row stops the key working. Like LinkedIdentity it
    has no ``manager`` column: nothing lists one Account's keys to another.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="host_keys")
    #: Which server has it, to tell the keys apart.
    name = models.CharField(max_length=100)
    digest = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="hostkey_user_name"),
        ]

    def __str__(self) -> str:
        return f"{self.name} for {self.user}"


class LinkedIdentity(models.Model):
    """UX-03 (ADR-0052) - an identity at Discord, Google or Steam that this
    Account has linked. It can sign the Account in, and the Account can unlink
    it again.

    ``uid`` is the provider's stable id (Discord user id, Google ``sub``,
    SteamID64). One identity belongs to one Account, and an Account has at most
    one identity per provider. No provider tokens are stored. There is no
    ``manager`` column: a row is only ever reached through ``request.user``.
    """

    PROVIDER_CHOICES = [
        ("discord", "Discord"),
        ("google", "Google"),
        ("steam", "Steam"),
    ]

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="linked_identities"
    )
    provider = models.CharField(max_length=16, choices=PROVIDER_CHOICES)
    uid = models.CharField(max_length=64)
    display_name = models.CharField(max_length=255, blank=True)
    linked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "uid"], name="linkedidentity_provider_uid"
            ),
            models.UniqueConstraint(
                fields=["user", "provider"], name="linkedidentity_user_provider"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} on {self.get_provider_display()}"


class InviteRedemption(models.Model):
    """One Account created through an ``Invite``. ``user`` goes NULL when that
    Account is deleted; the row stays, as the record of a use spent."""

    invite = models.ForeignKey(
        Invite, on_delete=models.CASCADE, related_name="redemptions"
    )
    user = models.OneToOneField(
        User,
        null=True,
        on_delete=models.SET_NULL,
        related_name="invite_redemption",
    )
    redeemed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["redeemed_at"]

    def __str__(self) -> str:
        return f"{self.user or 'deleted Account'} via {self.invite}"
