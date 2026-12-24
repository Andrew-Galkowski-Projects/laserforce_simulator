"""UX-03 (ADR-0052) - the linking services: which Account holds an identity,
link one, unlink one, and (#648) make an Account from one.

There is no matching by email anywhere (decision 13): an identity belongs to
an Account only once that Account has linked it.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction

from .forms import ProviderSignupForm, redeem_invite
from .models import LinkedIdentity, User
from .providers import ProviderIdentity


class IdentityLinkedElsewhere(Exception):
    """Another Account holds this ``(provider, uid)``. Nothing moves."""


class ProviderAlreadyLinked(Exception):
    """This Account already holds a different identity at this provider."""


class LastSignInMethod(Exception):
    """Unlinking would leave the Account no way to sign in: it has no usable
    password and this is its only Linked identity."""


def account_for(identity: ProviderIdentity) -> User | None:
    """The Account that linked ``identity``, or ``None``."""
    link = (
        LinkedIdentity.objects.select_related("user")
        .filter(provider=identity.provider, uid=identity.uid)
        .first()
    )
    return link.user if link is not None else None


def link_identity(user: User, identity: ProviderIdentity) -> LinkedIdentity:
    """Link ``identity`` to ``user``; the same identity again refreshes its name.

    Raises ``ProviderAlreadyLinked`` when ``user`` holds another identity at
    this provider, and ``IdentityLinkedElsewhere`` when another Account holds
    this one. The ``(provider, uid)`` constraint is that second check, so an
    insert that loses a race to another Account is refused the same way.
    """
    if (
        account_for(identity) is None
        and user.linked_identities.filter(provider=identity.provider).exists()
    ):
        raise ProviderAlreadyLinked
    try:
        with transaction.atomic():
            link, _created = LinkedIdentity.objects.update_or_create(
                user=user,
                provider=identity.provider,
                uid=identity.uid,
                defaults={"display_name": identity.display_name},
            )
    except IntegrityError as error:
        raise IdentityLinkedElsewhere from error
    return link


def unlink(user: User, provider: str) -> None:
    """Remove ``user``'s link at ``provider``.

    Raises ``LinkedIdentity.DoesNotExist`` when ``user`` has none there, and
    ``LastSignInMethod`` when ``user`` has no usable password and this is its
    only Linked identity (it could never sign in again).
    """
    link = user.linked_identities.get(provider=provider)
    if not user.has_usable_password() and user.linked_identities.count() == 1:
        raise LastSignInMethod
    link.delete()


def create_account_from_identity(
    form: ProviderSignupForm, identity: ProviderIdentity
) -> User:
    """#648 - the Account a provider sign-up makes, from a valid ``form``.

    One ``transaction.atomic``: the User (no usable password; it signs in
    through ``identity`` until it sets one), the Invite redemption and the
    ``LinkedIdentity``. When another Account linked ``identity`` since the
    callback, the ``(provider, uid)`` constraint refuses the link and
    ``IdentityLinkedElsewhere`` rolls the whole block back, so no Account is
    left and no Invite use is spent. A last Invite use spent since the form
    check raises ``forms.ValidationError`` (``invalid``), rolled back the same
    way.
    """
    data = form.cleaned_data
    with transaction.atomic():
        user = User.objects.create_user(
            data["email"], password=None, username=data["username"]
        )
        redeem_invite(data["invite"], user)
        try:
            with transaction.atomic():
                LinkedIdentity.objects.create(
                    user=user,
                    provider=identity.provider,
                    uid=identity.uid,
                    display_name=identity.display_name,
                )
        except IntegrityError as error:
            raise IdentityLinkedElsewhere from error
    return user
