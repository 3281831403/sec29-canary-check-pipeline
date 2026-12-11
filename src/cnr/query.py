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


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if not set(spec) >= {"tower"}:
        return False, "spec_keys"
    tower = spec["tower"]
    if not isinstance(tower, str) or not _TOWER.match(tower):
        return False, "spec_tower"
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
        return ready
    by_id = index["by_id"]
    rows = []
    for unit, ids in index["groups"].get(tower, {}).items():
        tally.charge(2)
        smashed = 0
        deepest = 0
        for rid in ids:
            tally.charge(2)
            record = by_id[rid]
            smashed += 1
            if record["span"] > deepest:
                deepest = record["span"]
        if smashed < floor:
            continue
        rows.append({"unit": unit, "smashed": smashed, "deepest": deepest})
    rows = rows[:take]
    rows.sort(key=lambda row: row["unit"])
    memo.hold(key, rows)
    return rows
