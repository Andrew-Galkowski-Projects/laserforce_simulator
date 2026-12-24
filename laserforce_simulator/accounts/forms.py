"""UX-01 — the auth forms (ADR-0038) the Accounts API binds (ADR-0039)."""

from typing import Any

from django import forms
from django.contrib.auth.forms import (
    PasswordChangeForm,
    SetPasswordForm,
    UserCreationForm,
)
from django.core.validators import RegexValidator
from django.db import transaction
from django.db.models import F

from .models import (
    USERNAME_INVALID_MESSAGE,
    USERNAME_PATTERN,
    USERNAME_TAKEN_MESSAGE,
    Invite,
    InviteRedemption,
    User,
)

INVALID_INVITE_MESSAGE = "This invite code is invalid or has already been used."
EXPIRED_INVITE_MESSAGE = "This invite has expired."
WRONG_EMAIL_INVITE_MESSAGE = "This invite is for a different email address."


def username_field() -> forms.CharField:
    """UX-03 (#646) - the required Username field every form that sets one
    shares (``RegisterForm``, ``UsernameForm``, #648's ``ProviderSignupForm``).

    No ``max_length``: the pattern already caps it at 30, and a second
    validator would add Django's own length message beside the house one.
    """
    return forms.CharField(
        label="Username",
        validators=[
            RegexValidator(USERNAME_PATTERN, USERNAME_INVALID_MESSAGE, code="invalid")
        ],
    )


def clean_username_value(username: str, account: User | None = None) -> str:
    """UX-03 (#646) - refuse a Username another Account holds, regardless of
    case. ``account`` is the Account being changed, which may keep its own
    name in another case. ``UniqueConstraint(Lower("username"))`` backs it."""
    taken = User.objects.filter(username__iexact=username)
    if account is not None and account.pk is not None:
        taken = taken.exclude(pk=account.pk)
    if taken.exists():
        raise forms.ValidationError(USERNAME_TAKEN_MESSAGE, code="unique")
    return username


def clean_email_value(email: str, taken: forms.ValidationError) -> str:
    """UX-03 - refuse an email another Account holds, regardless of case,
    with ``taken``: each sign-up form words it its own way."""
    if User.objects.filter(email__iexact=email).exists():
        raise taken
    return email


def invite_field() -> forms.CharField:
    """The required Invite code field both sign-up forms share."""
    return forms.CharField(
        label="Invite code",
        error_messages={"required": "An invite code is required to register."},
    )


def clean_invite_code(code: str) -> Invite:
    """The redeemable ``Invite`` behind ``code``: ``invalid`` for an unknown or
    used-up code, ``expired`` past ``expires_at``."""
    invite = Invite.objects.filter(code=code.strip()).first()
    if invite is None or not invite.uses_left:
        raise forms.ValidationError(INVALID_INVITE_MESSAGE, code="invalid")
    if invite.is_expired:
        raise forms.ValidationError(EXPIRED_INVITE_MESSAGE, code="expired")
    return invite


def check_invite_email(form: forms.BaseForm, cleaned: dict[str, Any]) -> None:
    """``wrong_email`` on ``invite`` when an email-locked Invite meets another
    address (regardless of case)."""
    invite = cleaned.get("invite")
    email = cleaned.get("email")
    if invite and email and invite.email and invite.email.lower() != email.lower():
        form.add_error(
            "invite",
            forms.ValidationError(WRONG_EMAIL_INVITE_MESSAGE, code="wrong_email"),
        )


class InviteUsedUp(Exception):
    """The Invite's last use went between the form check and the save. The
    API answers it as the form's ``invalid`` on ``invite``."""


def invite_used_up_error() -> forms.ValidationError:
    """The ``invite`` error ``InviteUsedUp`` becomes: an unknown or used-up
    code's, as ``clean_invite_code`` gives it."""
    return forms.ValidationError(INVALID_INVITE_MESSAGE, code="invalid")


def redeem_invite(invite: Invite, user: User) -> None:
    """Spend one use of ``invite`` on ``user``. Call inside the atomic block
    that created ``user``: when the last use is already gone it raises
    ``InviteUsedUp``, and the block rolls the Account back.

    The conditional increment means racing redemptions of the last use cannot
    both win.
    """
    claimed = Invite.objects.filter(pk=invite.pk, use_count__lt=F("max_uses")).update(
        use_count=F("use_count") + 1
    )
    if not claimed:
        raise InviteUsedUp
    InviteRedemption.objects.create(invite=invite, user=user)


class RegisterForm(UserCreationForm):
    """UX-01 — invite-only self-registration: email + password + confirm, plus
    a redeemable ``Invite`` code. ``save`` spends one of the invite's uses and
    records the redemption. UX-03 (#646) adds the required ``username``.
    """

    class Meta:
        model = User
        fields = ("email", "username")

    email = forms.EmailField(label="Email")
    username = username_field()
    password1 = forms.CharField(
        label="Password", strip=False, widget=forms.PasswordInput
    )
    password2 = forms.CharField(
        label="Confirm password", strip=False, widget=forms.PasswordInput
    )
    invite = invite_field()

    def clean_username(self) -> str:
        """Replaces ``UserCreationForm``'s check, which has Django's message."""
        return clean_username_value(self.cleaned_data["username"])

    def email_taken_error(self) -> forms.ValidationError:
        """Django's own ``unique`` error for the email field, so an email
        taken in another case reads as an exact duplicate always has."""
        return User().unique_error_message(User, ("email",))

    def clean_email(self) -> str:
        return clean_email_value(self.cleaned_data["email"], self.email_taken_error())

    def clean_invite(self) -> Invite:
        return clean_invite_code(self.cleaned_data["invite"])

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        check_invite_email(self, cleaned)
        return cleaned

    @transaction.atomic
    def save(self, commit: bool = True) -> User:
        """Raises ``InviteUsedUp`` (the Account rolled back) when the Invite's
        last use went since the form check."""
        user = super().save(commit=commit)
        if commit:
            redeem_invite(self.cleaned_data["invite"], user)
        return user


def email_taken_message(provider_label: str) -> str:
    return (
        "An Account with this email already exists. "
        f"Sign in with it and link {provider_label} under Account."
    )


class ProviderSignupForm(forms.Form):
    """UX-03e (#648) - account setup after signing in with an unlinked
    identity (``POST oauth/complete/``): Username, Email and Invite code.

    The Invite checks and messages are ``RegisterForm``'s. A taken email
    (regardless of case) is ``email_taken``, telling the person to sign in
    with that Account and link ``provider_label`` there instead. It saves
    nothing: ``linking.create_account_from_identity`` makes the Account.
    """

    username = username_field()
    email = forms.EmailField(label="Email")
    invite = invite_field()

    def __init__(self, *args: Any, provider_label: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.provider_label = provider_label

    def clean_username(self) -> str:
        return clean_username_value(self.cleaned_data["username"])

    def email_taken_error(self) -> forms.ValidationError:
        return forms.ValidationError(
            email_taken_message(self.provider_label), code="email_taken"
        )

    def clean_email(self) -> str:
        email = User.objects.normalize_email(self.cleaned_data["email"])
        return clean_email_value(email, self.email_taken_error())

    def clean_invite(self) -> Invite:
        return clean_invite_code(self.cleaned_data["invite"])

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        check_invite_email(self, cleaned)
        return cleaned


class UsernameForm(forms.ModelForm):
    """UX-03 (#646) - set or change an Account's Username (``PATCH me``).

    Bound with ``instance=request.user``, so the Account may change only the
    case of its own name; any other Account's name, in any case, is taken.
    """

    class Meta:
        model = User
        fields = ("username",)

    username = username_field()

    def clean_username(self) -> str:
        return clean_username_value(self.cleaned_data["username"], self.instance)


class StyledSetPasswordForm(SetPasswordForm):
    """UX-03e (#648) - Django's ``SetPasswordForm`` (no current password) with
    the house labels, for an Account made through a provider."""

    new_password1 = forms.CharField(
        label="New password", strip=False, widget=forms.PasswordInput
    )
    new_password2 = forms.CharField(
        label="Confirm new password", strip=False, widget=forms.PasswordInput
    )


class StyledPasswordChangeForm(PasswordChangeForm):
    """UX-01 — `PasswordChangeForm` with the house labels."""

    old_password = forms.CharField(
        label="Current password", strip=False, widget=forms.PasswordInput
    )
    new_password1 = forms.CharField(
        label="New password", strip=False, widget=forms.PasswordInput
    )
    new_password2 = forms.CharField(
        label="Confirm new password", strip=False, widget=forms.PasswordInput
    )
