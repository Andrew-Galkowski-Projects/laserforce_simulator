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
from accounts.linking import (
    IdentityLinkedElsewhere,
    ProviderAlreadyLinked,
    account_for,
    link_identity,
    unlink,
)
from accounts.models import LinkedIdentity, User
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
