"""Intake for the guard report.

Six colon separated fields per line.  A tower is ``twr-`` and three to eight
lower case letters, a unit starts with a lower case letter and carries three to
sixteen lower case letters, digits or underscores, a slot is a decimal number
from zero to sixty three, the word is eight lower case hex digits, a span is a
decimal number from one to one thousand and twenty four, and a claim is
``intact`` or ``smashed``.

A line is taken whole or refused under the first rule it broke; a refused line
never reaches the table.  Each line costs one unit, each admitted reading two
more.
"""

from __future__ import annotations

import hashlib
import re

from . import CLAIMS, Tally

_TOWER = re.compile(r"^twr-[a-z]{3,8}$")
_UNIT = re.compile(r"^[a-z][a-z0-9_]{2,15}$")
_DEC = re.compile(r"^[0-9]{1,4}$")
_WORD = re.compile(r"^[0-9a-f]{8}$")


def honest(tower, unit, slot):
    """The guard word a clean build of this frame leaves behind."""
    seed = "%s/%s/%d" % (tower, unit, slot)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8]


def read(lines, tally=None):
    """Split raw lines into records; returns ``(records, refused)``."""
    tally = Tally() if tally is None else tally
    records = []
    refused = {}

    def refuse(code):
        refused[code] = refused.get(code, 0) + 1

    for line in lines:
        tally.charge(1)
        parts = line.strip().split(":")
        if len(parts) != 6:
            refuse("bad_shape")
            continue
        tower, unit, slot_text, cookie, span_text, claim = parts
        if not _TOWER.match(tower):
            refuse("bad_tower")
            continue
        if not _UNIT.match(unit):
            refuse("bad_unit")
            continue
        if not _DEC.match(slot_text):
            refuse("bad_slot")
            continue
        slot = int(slot_text)
        if slot > 63:
            refuse("bad_slot")
            continue
        if not _DEC.match(span_text):
            refuse("bad_span")
            continue
        span = int(span_text)
        if span < 1 or span > 1024:
            refuse("bad_span")
            continue
        if not _WORD.match(cookie):
            refuse("bad_word")
            continue
        if claim not in CLAIMS:
            refuse("bad_claim")
            continue
        # The claim is advisory: the word decides whether the frame was smashed.
        state = "intact" if cookie == honest(tower, unit, slot) else "smashed"
        tally.charge(2)
        records.append(
            {
                "id": len(records),
                "tower": tower,
                "unit": unit,
                "slot": slot,
                "cookie": cookie,
                "span": span,
                "claim": claim,
                "state": state,
            }
        )
    return records, refused
