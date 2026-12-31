"""IMPORT-13: make or take back the key a game server sends matches with.

python manage.py host_key --user manager@example.com --name "arena pc"
python manage.py host_key --user manager@example.com --name "arena pc" --revoke
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from accounts.host_keys import create_host_key
from accounts.models import HostKey, User


class Command(BaseCommand):
    help = "Make (or --revoke) a Host key: a game server's key to add matches."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--user", required=True, help="Email of the Account the matches go to."
        )
        parser.add_argument("--name", required=True, help="Which server it is for.")
        parser.add_argument("--revoke", action="store_true", help="Stop it working.")

    def handle(self, *args: Any, **options: Any) -> None:
        email, name = options["user"], options["name"]
        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            raise CommandError(f"No account with email {email!r}.")
        same = HostKey.objects.filter(user=user, name=name)
        if options["revoke"]:
            if not same.delete()[0]:
                raise CommandError(f"{email} has no key called {name!r}.")
            self.stdout.write(self.style.SUCCESS(f"The key {name!r} stopped working."))
            return
        if same.exists():
            raise CommandError(f"{email} already has a key called {name!r}.")
        self.stdout.write("Copy this key now; it is not shown again:")
        self.stdout.write(create_host_key(user, name))
