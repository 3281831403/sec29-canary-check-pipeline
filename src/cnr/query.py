"""Question screening and row assembly.

A question names a tower, a floor on smashed readings and a cap on rows.
Screening is strict: exactly those three keys, a tower shaped like a name, a
floor inside the documented span and a cap inside its own.  A refused question
moves nothing.

Only smashed readings count.  A row is one unit of the named tower: how many of
its readings came back smashed and how many slots the deepest smashed frame
spanned.  Units below the floor are dropped, the rest come out by smashed
count, then by depth, then by name, and only then is the list cut.
"""

from __future__ import annotations

import re

from . import Tally

_TOWER = re.compile(r"^twr-[a-z]{3,8}$")
_KEYS = {"tower", "min_smashed", "take"}
_MAX_FLOOR = 6
_MAX_TAKE = 12


def _plain_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if set(spec) != _KEYS:
        return False, "spec_keys"
    tower = spec["tower"]
    if not isinstance(tower, str) or not _TOWER.match(tower):
        return False, "spec_tower"
    floor = spec["min_smashed"]
    if not _plain_int(floor) or floor < 0 or floor > _MAX_FLOOR:
        return False, "spec_floor"
    take = spec["take"]
    if not _plain_int(take) or take < 1 or take > _MAX_TAKE:
        return False, "spec_take"
    return True, ""


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    tower = spec.get("tower", "")
    floor = spec.get("min_smashed", 0)
    take = spec.get("take", 0)
    key = (tower, floor, take)
    ready = memo.take(key)
    if ready is not None:
        return [dict(row) for row in ready]
    units = index.get("units")
    if units is None:
        units = {}
        for record in index["records"]:
            slot = units.setdefault(record["tower"], {}).setdefault(
                record["unit"], {"smashed": 0, "deepest": 0}
            )
            if record["state"] == "smashed":
                slot["smashed"] += 1
                if record["span"] > slot["deepest"]:
                    slot["deepest"] = record["span"]
    rows = []
    for unit, slot in units.get(tower, {}).items():
        tally.charge(2)
        if slot["smashed"] < floor:
            continue
        rows.append(
            {"unit": unit, "smashed": slot["smashed"], "deepest": slot["deepest"]}
        )
    rows.sort(key=lambda row: (-row["smashed"], -row["deepest"], row["unit"]))
    rows = rows[:take]
    memo.hold(key, rows)
    return [dict(row) for row in rows]
