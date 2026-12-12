"""Guard table over admitted readings.

A question starts at one tower, so the table keeps that tower's units and,
under each unit, the smashed count and deepest span ready to read.  The packed
form keeps one flat array per reading: tower slot, unit slot, slot, span and
state slot.  Units and towers are interned once, so nothing is written twice.
"""

from __future__ import annotations

import json

from . import STATES, Tally

_MAGIC = "CG2"


def _aggregate(records):
    """Per tower, per unit: smashed count and deepest smashed span."""
    units = {}
    groups = {}
    for record in records:
        tower = record["tower"]
        unit = record["unit"]
        slot = units.setdefault(tower, {}).setdefault(
            unit, {"smashed": 0, "deepest": 0}
        )
        groups.setdefault(tower, {}).setdefault(unit, []).append(record["id"])
        if record["state"] == "smashed":
            slot["smashed"] += 1
            if record["span"] > slot["deepest"]:
                slot["deepest"] = record["span"]
    return units, groups


def build(records, tally=None):
    """Group admitted readings by tower, then by unit."""
    tally = Tally() if tally is None else tally
    records = list(records)
    for record in records:
        tally.charge(1)
    units, groups = _aggregate(records)
    for tower_units in units.values():
        tally.charge(len(tower_units))
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "units": units,
        "keys": sorted(units),
    }


def serialize(index, tally=None):
    """Write the table out as bytes."""
    tally = Tally() if tally is None else tally
    names = index["keys"]
    place = {name: position for position, name in enumerate(names)}
    unit_names = sorted(
        {record["unit"] for record in index["records"]}
    )
    unit_place = {name: position for position, name in enumerate(unit_names)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            [
                place[record["tower"]],
                unit_place[record["unit"]],
                record["slot"],
                record["span"],
                STATES.index(record["state"]),
            ]
        )
    payload = {"m": _MAGIC, "k": names, "u": unit_names, "r": rows}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["k"])
    unit_names = list(payload["u"])
    records = []
    for packed in payload["r"]:
        tower_slot, unit_slot, slot, span, state_slot = packed
        records.append(
            {
                "id": len(records),
                "tower": names[tower_slot],
                "unit": unit_names[unit_slot],
                "slot": int(slot),
                "cookie": "",
                "span": int(span),
                "claim": "",
                "state": STATES[state_slot],
            }
        )
    units, groups = _aggregate(records)
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "units": units,
        "keys": sorted(units),
    }
