"""Canary readings from a hardened build farm.

Stages exchange plain dicts; these shapes are the frozen contract:

    Record = {"id": int, "tower": str, "unit": str, "slot": int,
              "cookie": str, "span": int, "claim": str, "state": str}
    Row    = {"unit": str, "smashed": int, "deepest": int}
    Spec   = {"tower": str, "min_smashed": int, "take": int}

One line is one guard word a tower left behind for one unit.  Six colon
separated fields: the tower, the unit inside it, the slot of the guarded frame,
the eight hex digits that came back, how many slots the frame spanned, and what
the farm claims happened.

A word is honest when it is the first eight hex digits of the SHA-256 of
``<tower>/<unit>/<slot>`` in UTF-8; every other word is a smashed frame.  The
farm's claim is advisory and never decides a reading: whatever the claim says,
a word that disagrees with the honest one is taken as smashed.

A row is one unit of one tower: how many of its readings came back smashed and
how many slots the deepest smashed frame spanned.

Every stage charges abstract work units for what it touches; a caller may hand
in a :class:`Tally`, otherwise the stage keeps a throw-away counter.
"""

from __future__ import annotations

__all__ = ["Tally", "STATES", "CLAIMS", "__version__"]

__version__ = "1"

STATES = ("intact", "smashed")
CLAIMS = ("intact", "smashed")


class Tally:
    """Counts abstract work units charged by the stages that touch a reading."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def charge(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Tally(units=%d)" % self.units
