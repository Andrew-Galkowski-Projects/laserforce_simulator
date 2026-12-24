"""UX-01 — tests for the custom **Account** model (`accounts.User`).

Seam contract: `.claude/worktrees/ux-01-seam-contract.md` §1.3 (the model) and
§11.3 (test boundary: `USERNAME_FIELD`, `REQUIRED_FIELDS`, email uniqueness, `UserManager.create_user` / `create_superuser` behaviour and
their `ValueError`s).

NAMING: an Account becomes a row's **Manager** via the `manager` FK on each
Ownership root. It is never the **Owner** — that is the fictional boss of
ADR-0026, which has no login.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import (
    USERNAME_INVALID_MESSAGE,
    USERNAME_TAKEN_MESSAGE,
    User,
    UserManager,
)


class TestUserModelShape(TestCase):
    """§1.3 — the locked field/attribute shape of `accounts.User`."""

    def test_auth_user_model_is_accounts_user(self) -> None:
        self.assertIs(get_user_model(), User)

    def test_username_is_an_optional_30_character_column(self) -> None:
        """UX-03 brought `username` back as the optional **Username**; rows
        made before it keep NULL."""
        field = User._meta.get_field("username")
        self.assertEqual(field.max_length, 30)
        self.assertTrue(field.null)
        self.assertTrue(field.blank)
        user = User.objects.create_user(email="old@example.com", password=None)
        self.assertIsNone(user.username)

    def test_username_field_is_email(self) -> None:
        self.assertEqual(User.USERNAME_FIELD, "email")

    def test_required_fields_is_empty(self) -> None:
        self.assertEqual(User.REQUIRED_FIELDS, [])

    def test_email_is_unique(self) -> None:
        self.assertTrue(User._meta.get_field("email").unique)

    def test_manager_is_the_custom_user_manager(self) -> None:
        self.assertIsInstance(User.objects, UserManager)

    def test_str_is_the_email(self) -> None:
        user = User.objects.create_user(email="str@example.com", password="pw-Str-1234")
        self.assertEqual(str(user), "str@example.com")

    def test_no_extra_profile_fields(self) -> None:
        """The model adds no profile columns beyond `AbstractUser`'s."""
        names = {f.name for f in User._meta.get_fields()}
        for unexpected in ("display_name", "avatar", "bio", "manager", "owner"):
            self.assertNotIn(unexpected, names)


class TestUsername(TestCase):
    """UX-03 (#646) - the model's own Username rules: the validator and the
    case-insensitive unique constraint that backs the forms' check."""

    def test_valid_username_with_underscore_and_dash_passes(self) -> None:
        user = User(email="ok@example.com", username="Bob_the-1")
        user.full_clean(exclude=["password"])

    def test_malformed_usernames_fail_with_the_house_message(self) -> None:
        for bad in ("bo b", "bo", "b" * 31):
            with self.subTest(username=bad):
                user = User(email="bad@example.com", username=bad)
                with self.assertRaises(ValidationError) as ctx:
                    user.full_clean(exclude=["password"])
                self.assertIn(
                    USERNAME_INVALID_MESSAGE, ctx.exception.message_dict["username"]
                )

    def test_username_taken_regardless_of_case_is_refused_by_the_database(
        self,
    ) -> None:
        User.objects.create_user(email="bob1@example.com", username="Bob")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(email="bob2@example.com", username="bob")

    def test_constraint_violation_reads_as_taken(self) -> None:
        User.objects.create_user(email="bob1@example.com", username="Bob")
        user = User(email="bob2@example.com", username="bob")
        with self.assertRaises(ValidationError) as ctx:
            user.validate_constraints()
        self.assertIn(USERNAME_TAKEN_MESSAGE, str(ctx.exception))

    def test_many_accounts_may_have_no_username(self) -> None:
        emails = ["a@example.com", "b@example.com"]
        for email in emails:
            User.objects.create_user(email=email)
        unnamed = User.objects.filter(email__in=emails, username__isnull=True)
        self.assertEqual(unnamed.count(), 2)


class TestUserAdminUsername(TestCase):
    """UX-03 (#646) - Django Admin shows the Username, and saving an Account
    with the field left blank stores NULL (so blanks never collide)."""

    def setUp(self) -> None:
        self.admin = User.objects.create_superuser("boss@example.com", "pw-Boss-1234")
        self.client.force_login(self.admin)

    def test_changelist_shows_the_username(self) -> None:
        User.objects.create_user(email="named@example.com", username="Nelly_7")
        response = self.client.get(reverse("admin:accounts_user_changelist"))
        self.assertContains(response, "Nelly_7")

    def test_saving_a_blank_username_stores_null(self) -> None:
        user = User.objects.create_user(email="blank@example.com", username="Blanky")
        url = reverse("admin:accounts_user_change", args=[user.pk])
        form = self.client.get(url).context["adminform"].form
        data = {
            name: value
            for name, value in form.initial.items()
            if value is not None and name not in ("groups", "user_permissions")
        }
        data.update({"username": "", "last_login_0": "", "last_login_1": ""})
        data["date_joined_0"] = user.date_joined.strftime("%Y-%m-%d")
        data["date_joined_1"] = user.date_joined.strftime("%H:%M:%S")
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        user.refresh_from_db()
        self.assertIsNone(user.username)


class TestUserManagerCreateUser(TestCase):
    """§1.3 — `UserManager.create_user` happy path and failure mode."""

    def test_create_user_persists_and_hashes_password(self) -> None:
        user = User.objects.create_user(
            email="new@example.com", password="pw-Create-1234"
        )
        self.assertEqual(user.email, "new@example.com")
        self.assertTrue(user.check_password("pw-Create-1234"))
        self.assertNotEqual(user.password, "pw-Create-1234")
        self.assertTrue(User.objects.filter(pk=user.pk).exists())

    def test_create_user_defaults_are_not_staff_not_superuser(self) -> None:
        user = User.objects.create_user(
            email="plain@example.com", password="pw-Plain-1234"
        )
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_create_user_normalises_the_email_domain(self) -> None:
        """`BaseUserManager.normalize_email` lowercases the domain part."""
        user = User.objects.create_user(
            email="Mixed@EXAMPLE.COM", password="pw-Mixed-1234"
        )
        self.assertEqual(user.email, "Mixed@example.com")

    def test_create_user_accepts_a_none_password(self) -> None:
        """`password=None` sets an unusable password rather than raising."""
        user = User.objects.create_user(email="nopw@example.com", password=None)
        self.assertFalse(user.has_usable_password())

    def test_create_user_without_email_raises_value_error(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            User.objects.create_user(email="", password="pw-Empty-1234")
        self.assertIn("email", str(ctx.exception).lower())

    def test_create_user_with_none_email_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            User.objects.create_user(email=None, password="pw-None-1234")

    def test_duplicate_email_is_rejected(self) -> None:
        User.objects.create_user(email="dup@example.com", password="pw-Dup-1234")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    email="dup@example.com", password="pw-Dup2-1234"
                )


class TestUserManagerCreateSuperuser(TestCase):
    """§1.3 — `UserManager.create_superuser` happy path and both `ValueError`s."""

    def test_create_superuser_sets_both_flags(self) -> None:
        user = User.objects.create_superuser(
            email="root@example.com", password="pw-Root-1234"
        )
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertEqual(user.email, "root@example.com")

    def test_create_superuser_rejects_is_staff_false(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            User.objects.create_superuser(
                email="badstaff@example.com",
                password="pw-Bad-1234",
                is_staff=False,
            )
        self.assertIn("is_staff", str(ctx.exception))

    def test_create_superuser_rejects_is_superuser_false(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            User.objects.create_superuser(
                email="badsuper@example.com",
                password="pw-Bad-1234",
                is_superuser=False,
            )
        self.assertIn("is_superuser", str(ctx.exception))

    def test_create_superuser_without_email_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            User.objects.create_superuser(email="", password="pw-Bad-1234")
