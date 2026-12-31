"""LIVE-08: the one error the game server shows to a person."""


class GameError(ValueError):
    """What a member asked for cannot be done; the text is for them."""
