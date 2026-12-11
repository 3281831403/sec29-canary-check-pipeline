"""Public checks for the canary guard report.

The report is generated deterministically, so a failure is reproducible.  These
checks pin what a batch says about itself, what a row looks like, how the floor
trims a row list, and that a broken line never reaches the table.
"""

from __future__ import annotations

import hashlib
import json
import random
import re

from cnr import pipeline

CORPUS = 240
BAD = 12

SUBJECTS = (
    "twr-edge",
    "twr-core",
    "twr-mesh",
    "twr-parse",
    "twr-crypto",
    "twr-iom",
)
UNITS = (
    "parse_args",
    "decrypt_block",
    "copy_frame",
    "walk_chain",
    "emit_record",
    "load_policy",
    "hash_leaf",
    "trim_buffer",
)
FLOORS = (0, 1, 2, 3, 4, 5)

ROW_FIELDS = ("unit", "smashed", "deepest")

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "records",
    "towers",
    "requests",
    "served",
    "memo_hits",
    "memo_misses",
    "top_towers",
    "version",
}

TOWER_RE = re.compile("^twr-[a-z]{3,8}$")
UNIT_RE = re.compile("^[a-z][a-z0-9_]{2,15}$")
DEC_RE = re.compile("^[0-9]{1,4}$")
WORD_RE = re.compile("^[0-9a-f]{8}$")


def honest(tower, unit, slot):
    seed = ("%s/%s/%d" % (tower, unit, slot)).encode("utf-8")
    return hashlib.sha256(seed).hexdigest()[:8]


def make_lines(seed, n):
    rng = random.Random(seed)
    out = []
    for position in range(n):
        tower = SUBJECTS[position] if position < len(SUBJECTS) else rng.choice(SUBJECTS)
        unit = rng.choice(UNITS)
        slot = rng.randint(0, 63)
        word = honest(tower, unit, slot)
        cookie = word if rng.random() < 0.55 else "%08x" % rng.getrandbits(32)
        span = rng.randint(1, 1024)
        clean = cookie == word
        claim = ("intact" if clean else "smashed") if rng.random() < 0.72 else (
            "smashed" if clean else "intact")
        out.append(":".join([tower, unit, str(slot), cookie, str(span), claim]))
    return out


def bad_lines():
    return [
        "twr-edge:copy_frame:1:0a1b2c3d",
        "twr-edge:copy_frame:1:0a1b2c3d:12:intact:extra",
        "TWX-edge:copy_frame:1:0a1b2c3d:12:intact",
        "twr-edge:Copy_Frame:1:0a1b2c3d:12:intact",
        "twr-edge:copy_frame:64:0a1b2c3d:12:intact",
        "twr-edge:copy_frame:-1:0a1b2c3d:12:intact",
        "twr-edge:copy_frame:1:0a1b2c3d:0:intact",
        "twr-edge:copy_frame:1:0a1b2c3d:1025:intact",
        "twr-edge:copy_frame:1:0A1B2C3D:12:intact",
        "twr-edge:copy_frame:1:0a1b2c3:12:intact",
        "twr-edge:copy_frame:1:0a1b2c3d:12:clean",
        "twr-edge:copy_frame:1:0a1b2c3d:12:",
    ]


def parse_reference(lines):
    records = []
    for line in lines:
        parts = line.strip().split(":")
        if len(parts) != 6:
            continue
        tower, unit, slot_text, cookie, span_text, claim = parts
        if not TOWER_RE.match(tower) or not UNIT_RE.match(unit):
            continue
        if not DEC_RE.match(slot_text) or not DEC_RE.match(span_text):
            continue
        slot, span = int(slot_text), int(span_text)
        if slot > 63 or not 1 <= span <= 1024:
            continue
        if not WORD_RE.match(cookie) or claim not in ("intact", "smashed"):
            continue
        records.append(
            {
                "id": len(records),
                "tower": tower,
                "unit": unit,
                "slot": slot,
                "span": span,
                "claim": claim,
                "state": "intact" if cookie == honest(tower, unit, slot) else "smashed",
            }
        )
    return records


def rank(row):
    return (-row["smashed"], -row["deepest"], row["unit"])


def reference_rows(records, spec):
    slots = {}
    for record in records:
        if record["tower"] != spec["tower"]:
            continue
        slot = slots.setdefault(record["unit"], {"smashed": 0, "deepest": 0})
        if record["state"] != "smashed":
            continue
        slot["smashed"] += 1
        if record["span"] > slot["deepest"]:
            slot["deepest"] = record["span"]
    rows = [
        {"unit": unit, "smashed": slot["smashed"], "deepest": slot["deepest"]}
        for unit, slot in slots.items()
        if slot["smashed"] >= spec["min_smashed"]
    ]
    rows.sort(key=rank)
    return rows[: spec["take"]]


def spec_at(tower, floor, take):
    return {"tower": tower, "min_smashed": floor, "take": take}


def test_batch_counts_taken_and_refused_lines():
    lines = make_lines(11, 48) + bad_lines()
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 48
    assert report["rejected"] == BAD
    assert report["records"] == 48
    assert sum(report["reject_reasons"].values()) == BAD


def test_row_shape_and_ranking():
    lines = make_lines(12, 240)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    spec = spec_at(SUBJECTS[0], 1, 5)
    answer = pipeline.ask(state, spec)
    assert answer["ok"] is True
    rows = answer["rows"]
    assert isinstance(rows, list)
    assert rows
    assert len(rows) <= 5
    for row in rows:
        assert set(row) == set(ROW_FIELDS)
        assert isinstance(row["smashed"], int) and not isinstance(row["smashed"], bool)
        assert isinstance(row["deepest"], int)
        assert row["smashed"] >= 1
        assert row["deepest"] >= 1
    assert [tuple(row[k] for k in ROW_FIELDS) for row in rows] == [
        tuple(row[k] for k in ROW_FIELDS) for row in reference_rows(reference, spec)
    ]
    order = [rank(row) for row in rows]
    assert order == sorted(order)


def test_floor_narrows_the_row_list():
    lines = make_lines(13, 200)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    for floor in FLOORS:
        spec = spec_at(SUBJECTS[1], floor, 12)
        got = pipeline.ask(state, spec)["rows"]
        assert got == reference_rows(reference, spec), floor
        assert all(row["smashed"] >= floor for row in got), floor


def test_refused_lines_stay_out_of_the_table():
    good = make_lines(14, 32)
    lines = good[:16] + bad_lines() + good[16:]
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 32
    assert report["rejected"] == BAD
    assert report["records"] == 32
    assert len(state["index"]["records"]) == 32


def test_summary_columns():
    lines = make_lines(15, 64)
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 64
    assert isinstance(report["top_towers"], list)
    assert len(report["top_towers"]) <= 3
    assert json.loads(pipeline.text(state)) == report
