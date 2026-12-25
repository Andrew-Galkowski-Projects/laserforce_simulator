"""UX-03a (spec #643): the ``LinkedIdentity`` model and the linking services.

``accounts.linking`` is exercised directly: ``account_for``, ``link_identity``
(idempotent, ``IdentityLinkedElsewhere``, ``ProviderAlreadyLinked``, the
``IntegrityError`` race) and ``unlink``. One fixture per guard condition.
"""

from __future__ import annotations

from unittest import mock

from django.contrib import admin
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts import linking
from accounts.forms import ProviderSignupForm
from accounts.linking import (
    IdentityLinkedElsewhere,
    LastSignInMethod,
    ProviderAlreadyLinked,
    account_for,
    create_account_from_identity,
    link_identity,
    unlink,
)
from accounts.models import Invite, InviteRedemption, LinkedIdentity, User
from accounts.providers import ProviderIdentity


def _identity(
    uid: str = "1001", provider: str = "discord", name: str = "Ace"
) -> ProviderIdentity:
    return ProviderIdentity(provider=provider, uid=uid, display_name=name, email=None)


class _Base(TestCase):
    def setUp(self) -> None:
        self.alice = User.objects.create_user("alice@example.com", "pw-alice-1")
        self.bob = User.objects.create_user("bob@example.com", "pw-bob-1")


class LinkedIdentityModelTests(_Base):
    def test_one_identity_belongs_to_one_account(self) -> None:
        LinkedIdentity.objects.create(user=self.alice, provider="discord", uid="1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LinkedIdentity.objects.create(user=self.bob, provider="discord", uid="1")

    def test_one_identity_per_provider_per_account(self) -> None:
        LinkedIdentity.objects.create(user=self.alice, provider="discord", uid="1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LinkedIdentity.objects.create(user=self.alice, provider="discord", uid="2")

    def test_the_same_uid_on_two_providers_is_two_identities(self) -> None:
        LinkedIdentity.objects.create(user=self.alice, provider="discord", uid="1")
        LinkedIdentity.objects.create(user=self.bob, provider="google", uid="1")
        self.assertEqual(LinkedIdentity.objects.count(), 2)

    def test_deleting_the_account_deletes_its_links(self) -> None:
        LinkedIdentity.objects.create(user=self.alice, provider="discord", uid="1")
        self.alice.delete()
        self.assertFalse(LinkedIdentity.objects.exists())

    def test_reverse_name_and_linked_at(self) -> None:
        link = LinkedIdentity.objects.create(
            user=self.alice, provider="google", uid="1", display_name="Al"
        )
        self.assertEqual(list(self.alice.linked_identities.all()), [link])
        self.assertIsNotNone(link.linked_at)

    def test_provider_choices(self) -> None:
        field = LinkedIdentity._meta.get_field("provider")
        self.assertEqual(
            [value for value, _label in field.choices],
            ["discord", "google", "steam"],
        )

    def test_it_stores_no_provider_tokens(self) -> None:
        names = {field.name for field in LinkedIdentity._meta.get_fields()}
        self.assertEqual(
            names, {"id", "user", "provider", "uid", "display_name", "linked_at"}
        )

    def test_admin_lists_it(self) -> None:
        self.assertIn(LinkedIdentity, admin.site._registry)


class AccountForTests(_Base):
    def test_the_account_that_linked_the_identity(self) -> None:
        LinkedIdentity.objects.create(user=self.alice, provider="discord", uid="1001")
        self.assertEqual(account_for(_identity()), self.alice)

    def test_none_when_nobody_linked_it(self) -> None:
        self.assertIsNone(account_for(_identity()))

    def test_the_same_uid_on_another_provider_is_not_a_match(self) -> None:
        LinkedIdentity.objects.create(user=self.alice, provider="google", uid="1001")
        self.assertIsNone(account_for(_identity()))


class LinkIdentityTests(_Base):
    def test_links_a_new_identity(self) -> None:
        link = link_identity(self.alice, _identity())
        self.assertEqual(
            (link.user, link.provider, link.uid, link.display_name),
            (self.alice, "discord", "1001", "Ace"),
        )

    def test_the_same_identity_again_is_a_no_op_that_refreshes_the_name(self) -> None:
        first = link_identity(self.alice, _identity(name="Ace"))
        again = link_identity(self.alice, _identity(name="Ace Two"))
        self.assertEqual(again.pk, first.pk)
        self.assertEqual(LinkedIdentity.objects.count(), 1)
        first.refresh_from_db()
        self.assertEqual(first.display_name, "Ace Two")

    def test_an_identity_on_another_account_is_refused(self) -> None:
        link_identity(self.bob, _identity())
        with self.assertRaises(IdentityLinkedElsewhere):
            link_identity(self.alice, _identity(name="Thief"))
        link = LinkedIdentity.objects.get()
        self.assertEqual((link.user, link.display_name), (self.bob, "Ace"))

    def test_a_second_uid_for_the_same_provider_is_refused(self) -> None:
        link_identity(self.alice, _identity(uid="1001"))
        with self.assertRaises(ProviderAlreadyLinked):
            link_identity(self.alice, _identity(uid="2002"))
        self.assertEqual(
            list(LinkedIdentity.objects.values_list("uid", flat=True)), ["1001"]
        )

    def test_both_guards_at_once_is_linked_elsewhere(self) -> None:
        # #647 gap (a): Bob holds the identity AND Alice has another uid at
        # that provider. "Someone else has it" wins over "unlink yours first".
        link_identity(self.bob, _identity(uid="1001"))
        link_identity(self.alice, _identity(uid="2002"))
        with self.assertRaises(IdentityLinkedElsewhere):
            link_identity(self.alice, _identity(uid="1001"))
        self.assertEqual(
            sorted(LinkedIdentity.objects.values_list("user__email", "uid")),
            [("alice@example.com", "2002"), ("bob@example.com", "1001")],
        )

    def test_another_provider_links_beside_the_first(self) -> None:
        link_identity(self.alice, _identity(provider="discord"))
        link_identity(self.alice, _identity(provider="google"))
        self.assertEqual(self.alice.linked_identities.count(), 2)

    def test_the_race_becomes_identity_linked_elsewhere(self) -> None:
        # Bob's row lands between the check and the insert: the check is made
        # to miss it, so only the (provider, uid) constraint can refuse.
        LinkedIdentity.objects.create(user=self.bob, provider="discord", uid="1001")
        with mock.patch.object(linking, "account_for", return_value=None):
            with self.assertRaises(IdentityLinkedElsewhere):
                link_identity(self.alice, _identity())
        self.assertEqual(LinkedIdentity.objects.get().user, self.bob)


class UnlinkTests(_Base):
    def test_removes_the_accounts_link(self) -> None:
        link_identity(self.alice, _identity())
        unlink(self.alice, "discord")
        self.assertFalse(LinkedIdentity.objects.exists())

    def test_no_link_for_that_provider_raises_does_not_exist(self) -> None:
        link_identity(self.alice, _identity(provider="google"))
        with self.assertRaises(LinkedIdentity.DoesNotExist):
            unlink(self.alice, "discord")
        self.assertEqual(LinkedIdentity.objects.count(), 1)

    def test_another_accounts_link_is_not_touched(self) -> None:
        link_identity(self.bob, _identity())
        with self.assertRaises(LinkedIdentity.DoesNotExist):
            unlink(self.alice, "discord")
        self.assertEqual(LinkedIdentity.objects.get().user, self.bob)


class LastSignInMethodTests(_Base):
    """#648 - ``LastSignInMethod`` ANDs two conditions: one fixture each."""

    def _no_password(self) -> None:
        self.alice.set_unusable_password()
        self.alice.save()

    def test_no_password_and_the_only_link_is_refused(self) -> None:
        self._no_password()
        link_identity(self.alice, _identity())
        with self.assertRaises(LastSignInMethod):
            unlink(self.alice, "discord")
        self.assertEqual(self.alice.linked_identities.count(), 1)

    def test_a_password_and_the_only_link_is_allowed(self) -> None:
        link_identity(self.alice, _identity())
        unlink(self.alice, "discord")
        self.assertFalse(self.alice.linked_identities.exists())

    def test_no_password_and_two_links_is_allowed(self) -> None:
        self._no_password()
        link_identity(self.alice, _identity())
        link_identity(self.alice, _identity(provider="google"))
        unlink(self.alice, "discord")
        self.assertEqual(
            list(self.alice.linked_identities.values_list("provider", flat=True)),
            ["google"],
        )

    def test_no_link_there_is_still_does_not_exist(self) -> None:
        self._no_password()
        link_identity(self.alice, _identity(provider="google"))
        with self.assertRaises(LinkedIdentity.DoesNotExist):
            unlink(self.alice, "discord")


class CreateAccountFromIdentityTests(TestCase):
    """#648 - the one transaction a provider sign-up makes the Account in."""

    def setUp(self) -> None:
        self.invite = Invite.objects.create()

    def _form(self, **overrides: str) -> ProviderSignupForm:
        data = {
            "username": "ace_1",
            "email": "ace@example.com",
            "invite": self.invite.code,
            **overrides,
        }
        form = ProviderSignupForm(data=data, provider_label="Discord")
        assert form.is_valid(), form.errors
        return form

    def test_user_redemption_and_link(self) -> None:
        user = create_account_from_identity(self._form(), _identity())
        self.assertEqual((user.email, user.username), ("ace@example.com", "ace_1"))
        self.assertFalse(user.has_usable_password())
        self.assertEqual(InviteRedemption.objects.get().user, user)
        self.invite.refresh_from_db()
        self.assertEqual(self.invite.use_count, 1)
        link = user.linked_identities.get()
        self.assertEqual(
            (link.provider, link.uid, link.display_name), ("discord", "1001", "Ace")
        )

    def test_an_identity_linked_elsewhere_rolls_everything_back(self) -> None:
        bob = User.objects.create_user("bob@example.com", "pw-bob-1")
        LinkedIdentity.objects.create(user=bob, provider="discord", uid="1001")
        form = self._form()
        with self.assertRaises(IdentityLinkedElsewhere):
            create_account_from_identity(form, _identity())
        self.assertFalse(User.objects.filter(email="ace@example.com").exists())
        self.assertFalse(InviteRedemption.objects.exists())
        self.invite.refresh_from_db()
        self.assertEqual(self.invite.use_count, 0)
        self.assertEqual(LinkedIdentity.objects.get().user, bob)
