import re

import pytest

from matches.sim_helpers import hunt, support_survival
from teams.models import Team, Player


@pytest.fixture
def switches_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """The engine as MECH-07 / MECH-17 built it: support_survival's four default
    switches (on since 2026-11-06) turned off, so a test of those rules measures them
    directly. ``test_support_survival.py`` measures each switch on and off."""
    for name in (
        "TARGET_PRIORITY",
        "HIDDEN_SUPPORT_CELLS",
        "MEDIC_HOLDS_POSITION",
        "AMMO_HIDES_FREELY",
    ):
        monkeypatch.setattr(support_survival, name, False)


@pytest.fixture
def no_hunt(monkeypatch: pytest.MonkeyPatch) -> None:
    """CAL-10's Hunt off, for a test of another goal rule whose scene holds only one or
    two enemies, which would start one. ``test_hunt.py`` measures the Hunt."""
    monkeypatch.setattr(hunt, "HUNT_LEFT", 0)


# RV-05: ReportLab writes every embedded RGB image as an XObject whose
# dictionary carries ``/ColorSpace /DeviceRGB`` (the one shared soft mask for
# the charts' alpha channel is ``/DeviceGray``, so it is not counted), and it
# writes each page object with its ``/XObject`` resources inline as
# ``/FormXob.<hash>`` names. Counting those byte markers needs no PDF parser.
_PDF_IMAGE_MARKER = b"/ColorSpace /DeviceRGB"
_PDF_PAGE_OBJECT = re.compile(rb"/Type /Page\s")
_PDF_XOBJECT_NAME = b"/FormXob."


def pdf_image_count(pdf: bytes) -> int:
    """The number of RGB image XObjects embedded in ``pdf``."""
    return pdf.count(_PDF_IMAGE_MARKER)


def pdf_images_per_page(pdf: bytes) -> list[int]:
    """How many image XObjects each page draws, in page order.

    Reads ReportLab's page-object resource dictionaries (``/Type /Page``
    objects are written in document order) and counts the ``/FormXob.``
    resource names in each.
    """
    counts: list[int] = []
    for match in _PDF_PAGE_OBJECT.finditer(pdf):
        start = pdf.rfind(b" 0 obj", 0, match.start())
        page_object = pdf[start : match.end()]
        counts.append(page_object.count(_PDF_XOBJECT_NAME))
    return counts


class FakeAsyncResult:
    """Stand-in for a Celery ``AsyncResult`` with a fixed state. As in Celery,
    ``info`` is ``result`` (the progress meta, the return value, or the
    exception)."""

    def __init__(self, state: str, result=None) -> None:
        self.state = state
        self.result = result

    @property
    def info(self):
        return self.result


def make_team_with_slots(prefix: str) -> tuple:
    """Create a fully-slotted team with 6 players (commander/heavy/2 scouts/medic/ammo).

    Returns (team, players) where players maps role keys to Player instances.
    """
    team = Team.objects.create(name=f"{prefix} Team")
    p_cmd = Player.objects.create(team=team, name=f"{prefix} commander")
    p_hvy = Player.objects.create(team=team, name=f"{prefix} heavy")
    p_s1 = Player.objects.create(team=team, name=f"{prefix} scout1")
    p_s2 = Player.objects.create(team=team, name=f"{prefix} scout2")
    p_med = Player.objects.create(team=team, name=f"{prefix} medic")
    p_ammo = Player.objects.create(team=team, name=f"{prefix} ammo")
    team.slot_commander = p_cmd
    team.slot_heavy = p_hvy
    team.slot_scout_1 = p_s1
    team.slot_scout_2 = p_s2
    team.slot_medic = p_med
    team.slot_ammo = p_ammo
    team.save()
    players = {
        "commander": p_cmd,
        "heavy": p_hvy,
        "scout": p_s1,
        "scout_2": p_s2,
        "medic": p_med,
        "ammo": p_ammo,
    }
    return team, players


@pytest.fixture
def no_depth(monkeypatch: pytest.MonkeyPatch) -> None:
    """Goals are worth the same however far forward they are (SM5-03 off), for tests of
    the other parts of a goal's value."""
    from matches.sim_helpers import boldness

    monkeypatch.setattr(boldness, "DEPTH_WEIGHT", 0.0)
