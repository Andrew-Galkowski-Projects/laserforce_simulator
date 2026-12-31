"""IMPORT-13: store an ``fps_sm5`` match file as Imported rounds.

``import_match_file`` is the one way in, for the endpoint and the management
command. It uses the ``.tdf`` import's own storing, so every screen of an Imported
round shows these too, and adds what only the match file knows. It saves every
round of the match or nothing.
"""

from __future__ import annotations

import hashlib
import uuid

from accounts.models import User

from .match_file import SM5, read_match_file, round_cards, round_game, unpack
from .models import GameRound
from .tdf_import import LogSource, TdfImportError, one_import, store_round
from .tdf_parser import TdfError


def import_match_file(
    data: bytes, *, user: User, filename: str = ""
) -> list[GameRound]:
    """Store the match in ``data``, gzipped or not, as Rounds of ``user``.

    They are standalone Imported rounds of one Imported game, in round order.

    Raises:
        DuplicateLogError: ``user`` has already imported this match.
        TdfImportError: it is not a match file this app reads. In both cases
            nothing is saved.
    """
    try:
        text = unpack(data)
        file = read_match_file(text)
        rounds = [
            (number, round_game(file, number), round_cards(file, number))
            for number in file.round_numbers
        ]
        winners = {number: file.winner_of(number) for number in file.round_numbers}
    except TdfError as exc:
        raise TdfImportError(str(exc)) from exc
    # Of the unpacked file: gzip writes the same match in more than one way.
    digest, game_key = hashlib.sha256(text).hexdigest(), uuid.uuid4().hex
    with one_import(user, digest):
        return [
            store_round(
                game,
                LogSource(file.round_only(number), digest, filename),
                user,
                cards=cards,
                recorded_winner=winners[number],
                game_key=game_key,
                is_match_file=True,
                game_mode=file.data.get("mode", SM5),
                is_test=file.is_test,
            ).game_round
            for number, game, cards in rounds
        ]
