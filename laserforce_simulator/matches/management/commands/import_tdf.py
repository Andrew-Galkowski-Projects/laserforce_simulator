"""IMPORT-01: import a real game's ``.tdf`` log as a Round.

python manage.py import_tdf game.tdf --user manager@example.com
"""

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from accounts.models import User
from matches.tdf_import import TdfImportError, import_tdf


class Command(BaseCommand):
    help = "Import a real or fps_sm5 game's .tdf log as a Round of one Account."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("file", help="Path of the .tdf file.")
        parser.add_argument(
            "--user",
            required=True,
            help="Email address of the Account that will own the Round.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        path, email = Path(options["file"]), options["user"]
        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            raise CommandError(f"No account with email {email!r}.")
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise CommandError(f"Cannot read {path}: {exc.strerror}.")
        try:
            game_round = import_tdf(data, user=user, filename=path.name)
        except TdfImportError as exc:
            raise CommandError(str(exc))
        self.stdout.write(
            self.style.SUCCESS(f"Imported {path.name} as Round {game_round.pk}.")
        )
