"""IMPORT-13: import an ``fps_sm5`` match file, every round of it.

python manage.py import_match_file match.json.gz --user manager@example.com
"""

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from accounts.models import User
from matches.match_file_import import import_match_file
from matches.tdf_import import TdfImportError


class Command(BaseCommand):
    help = "Import an fps_sm5 match file (.json.gz) as Rounds of one Account."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("file", help="Path of the match file.")
        parser.add_argument(
            "--user",
            required=True,
            help="Email address of the Account that will own the Rounds.",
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
            game_rounds = import_match_file(data, user=user, filename=path.name)
        except TdfImportError as exc:
            raise CommandError(str(exc))
        numbers = ", ".join(str(game_round.pk) for game_round in game_rounds)
        self.stdout.write(
            self.style.SUCCESS(f"Imported {path.name} as Rounds: {numbers}.")
        )
