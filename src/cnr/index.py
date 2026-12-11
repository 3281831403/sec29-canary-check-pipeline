"""Guard table over admitted readings.

A question starts at one tower, so the table keeps that tower's units and,
under each unit, the reading ids in arrival order.  The packed form keeps one
flat list per reading: id, tower slot, unit, slot, span and state slot.  The
unit lists are rebuilt from that list, so nothing is written twice.
"""

from __future__ import annotations

import json

from . import STATES, Tally

_MAGIC = "CG1"


def build(records, tally=None):
    """Group admitted readings by tower, then by unit."""
    tally = Tally() if tally is None else tally
    groups = {}
    for record in records:
        tally.charge(1)
        slots = groups.setdefault(record["tower"], {})
        ids = slots.setdefault(record["unit"], [])
        if not ids:
            ids.append(record["id"])
        tally.charge(2)
    return {
        "records": list(records),
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }


def serialize(index, tally=None):
    """Write the table out as bytes."""
    tally = Tally() if tally is None else tally
    names = index["keys"]
    place = {name: position for position, name in enumerate(names)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            {
                "id": record["id"],
                "tower": place[record["tower"]],
                "unit": record["unit"],
                "slot": record["slot"],
                "span": record["span"],
                "state": STATES.index(record["state"]),
            }
        )
    payload = {
        "m": _MAGIC,
        "k": names,
        "r": rows,
        "g": {
            name: {unit: list(ids) for unit, ids in sorted(index["groups"][name].items())}
            for name in names
        },
    }
    return json.dumps(payload, sort_keys=True, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["k"])
    records = []
    groups = {}
    for packed in payload["r"]:
        rid = packed["id"]
        tower_slot = packed["tower"]
        unit = packed["unit"]
        slot = packed["slot"]
        span = packed["span"]
        state_slot = packed["state"]
        tower = names[tower_slot]
        records.append(
            {
                "id": int(rid),
                "tower": tower,
                "unit": unit,
                "slot": int(slot),
                "cookie": "",
                "span": int(span),
                "claim": "",
                "state": STATES[state_slot],
            }
        )
        groups.setdefault(tower, {}).setdefault(unit, []).append(int(rid))
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }
