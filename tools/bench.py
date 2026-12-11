"""Print every counted target beside its limit for this repository.

Usage, from the repository root::

    python tools/bench.py

The material is generated here, so a reading moves only when the implementation
moves.  One line per target: value, comparison, limit, verdict.  The last line
repeats the readings as JSON.
"""

from __future__ import annotations

import gc
import json
import hashlib
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cnr import Tally, cache, index, pipeline, query  # noqa: E402

CORPUS = 240
BAD = 12
QUERIES = 30
CAPACITY = 8

LARGE_CORPUS = 2400
LARGE_BAD = 120
LARGE_QUERIES = 300

ACCEPTED = CORPUS - BAD
LARGE_ACCEPTED = LARGE_CORPUS - LARGE_BAD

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
TAKES = (1, 2, 3, 4, 6)
CAPACITIES = (0, 1, 2, 8)

CODES = ("bad_shape", "bad_tower", "bad_unit", "bad_slot", "bad_span", "bad_word", "bad_claim")
SCOPE = "towers"
TOPS = "top_towers"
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

LIMITS = {"units": 1458, "take1": 1285, "intake": 1210, "bytes": 7239, "large": 119190, "peak": 1444783}

def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split(":")
        if len(parts) != 6:
            continue
        tower, unit, slot_text, cookie, span_text, claim = parts
        if not TOWER_RE.match(tower):
            continue
        if not UNIT_RE.match(unit):
            continue
        if not DEC_RE.match(slot_text):
            continue
        slot = int(slot_text)
        if slot < 0 or slot > 63:
            continue
        if not DEC_RE.match(span_text):
            continue
        span = int(span_text)
        if span < 1 or span > 1024:
            continue
        if not WORD_RE.match(cookie):
            continue
        if claim not in ("intact", "smashed"):
            continue
        healthy = "intact" if cookie == honest(tower, unit, slot) else "smashed"
        records.append(
            {
                "id": len(records),
                "tower": tower,
                "unit": unit,
                "slot": slot,
                "cookie": cookie,
                "span": span,
                "claim": claim,
                "state": healthy,
            }
        )
    return records


def rank(row):
    return (-row["smashed"], -row["deepest"], row["unit"])


def floor_ok(rows, floor):
    return all(row["smashed"] >= floor for row in rows)


def scope_of(records):
    return len({record["tower"] for record in records})


def reference_rows(records, spec):
    """Independent answer to one question, from records only."""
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


def top_of(records):
    counts = {}
    for record in records:
        if record["state"] != "smashed":
            continue
        counts[record["tower"]] = counts.get(record["tower"], 0) + 1
    return sorted(counts, key=lambda name: (-counts[name], name))[:3]


def spec_at(tower, floor, take):
    return {"tower": tower, "min_smashed": floor, "take": take}


def make_specs(seed, n, take=None):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        out.append(
            spec_at(
                rng.choice(SUBJECTS),
                rng.choice(FLOORS),
                take if take is not None else rng.choice(TAKES),
            )
        )
    return out


def f1(got, want):
    got_items = {tuple(row[field] for field in ROW_FIELDS) for row in got}
    want_items = {tuple(row[field] for field in ROW_FIELDS) for row in want}
    if not want_items:
        return 1.0 if not got_items else 0.0
    if not got_items:
        return 0.0
    common = len(got_items & want_items)
    if not common:
        return 0.0
    precision = common / len(got_items)
    recall = common / len(want_items)
    return 2 * precision * recall / (precision + recall)


BAD_SPECS = [
    "not a question",
    None,
    9,
    {},
    {"tower": SUBJECTS[0], "min_smashed": 1},
    {"tower": SUBJECTS[0], "min_smashed": 1, "take": 3, "unit": 1},
    {"tower": "", "min_smashed": 1, "take": 3},
    {"unit": SUBJECTS[0], "min_smashed": 1, "take": 3},
    {"tower": SUBJECTS[0].upper(), "min_smashed": 1, "take": 3},
    {"tower": SUBJECTS[0], "min_smashed": -1, "take": 3},
    {"tower": SUBJECTS[0], "min_smashed": 6 + 1, "take": 3},
    {"tower": SUBJECTS[0], "min_smashed": 1, "take": 0},
    {"tower": SUBJECTS[0], "min_smashed": 1, "take": 12 + 1},
    {"tower": SUBJECTS[0], "min_smashed": True, "take": 3},
]

def honest(tower, unit, slot):
    seed = ("%s/%s/%d" % (tower, unit, slot)).encode("utf-8")
    return hashlib.sha256(seed).hexdigest()[:8]


def make_lines(seed, n):
    """Deterministic guard report: every tower once, then a seeded spread."""
    rng = random.Random(seed)
    out = []
    for position in range(n):
        tower = SUBJECTS[position] if position < len(SUBJECTS) else rng.choice(SUBJECTS)
        unit = rng.choice(UNITS)
        slot = rng.randint(0, 63)
        word = honest(tower, unit, slot)
        if rng.random() < 0.55:
            cookie = word
        else:
            cookie = "%08x" % rng.getrandbits(32)
        span = rng.randint(1, 1024)
        clean = cookie == word
        if rng.random() < 0.72:
            claim = "intact" if clean else "smashed"
        else:
            claim = "smashed" if clean else "intact"
        out.append(":".join([tower, unit, str(slot), cookie, str(span), claim]))
    return out


def bad_lines():
    """Twelve broken readings, spread over the seven refusal codes."""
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


def malformed_24():
    """Twenty four broken lines spread over the same seven codes."""
    return [
        "a:b:c",
        "",
        "  ",
        "twr-edge:copy_frame:1:0a1b2c3d:12",
        "twr-edge:copy_frame:1:0a1b2c3d:12:intact:extra",
        "TWR-EDGE:copy_frame:1:0a1b2c3d:12:intact",
        "twr-edge:Copy_Frame:1:0a1b2c3d:12:intact",
        "twr-edge:1copy:1:0a1b2c3d:12:intact",
        "twr-edge:copy_frame:64:0a1b2c3d:12:intact",
        "twr-edge:copy_frame:-1:0a1b2c3d:12:intact",
        "twr-edge:copy_frame:\u0661\u0662:0a1b2c3d:12:intact",
        "twr-edge:copy_frame:1:0a1b2c3d:0:intact",
        "twr-edge:copy_frame:1:0a1b2c3d:1025:intact",
        "twr-edge:copy_frame:1:0a1b2c3d:\u0661\u0662:intact",
        "twr-edge:copy_frame:1:0a1b2c3d: 12:intact",
        "twr-edge:copy_frame:1:0A1B2C3D:12:intact",
        "twr-edge:copy_frame:1:0a1b2c3:12:intact",
        "twr-edge:copy_frame:1:0a1b2c3d0a:12:intact",
        "twr-edge:copy_frame:1:0a1b2c3d:12:clean",
        "twr-edge:copy_frame:1:0a1b2c3d:12:",
        "twr-edge:copy_frame:1:0a1b2c3d:12:intact.",
        "twr_edge:copy_frame:1:0a1b2c3d:12:intact",
        "twr-edge:copy_frame::0a1b2c3d:12:intact",
        "twr-edge:copy-frame:1:0a1b2c3d:12:intact",
    ]


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = (bad_lines() * (bad // len(bad_lines()) + 1))[:bad]
    return good[:half] + noisy + good[half:]



def readings():
    out = []
    lines = batch_with_rejects(21, CORPUS, BAD)
    reference = parse_reference(lines)

    tally = Tally()
    state = pipeline.open_batch(lines, capacity=CAPACITY, tally=tally)
    out.append(("intake units", tally.units, "<=", LIMITS["intake"]))
    report = pipeline.summary(state)
    out.append(("accepted lines", report["accepted"], "==", ACCEPTED))
    out.append(("rejected lines", report["rejected"], "==", BAD))
    out.append(("summary keys", len(report), "==", len(EXPECTED_FIELDS)))
    data = index.serialize(state["index"])
    out.append(("payload bytes", len(data), "<=", LIMITS["bytes"]))
    out.append(("same payload", 1 if index.serialize(state["index"]) == data else 0, "==", 1))

    asked = pipeline.open_batch(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.ask(asked, spec)["rows"], reference_rows(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", 0.95))
    out.append(("question units", asked["tally"].units, "<=", LIMITS["units"]))

    tight = pipeline.open_batch(lines, capacity=CAPACITY)
    tight_scores = []
    for spec in make_specs(32, QUERIES, take=1):
        tight_scores.append(f1(pipeline.ask(tight, spec)["rows"], reference_rows(reference, spec)))
    out.append(("take1 units", tight["tally"].units, "<=", LIMITS["take1"]))
    out.append(("take1 overlap", round(sum(tight_scores) / len(tight_scores), 4), ">=", 0.95))

    warm = pipeline.open_batch(lines, capacity=CAPACITY)
    warm_specs = [
        spec_at(SUBJECTS[position % 3], FLOORS[position % len(FLOORS)], 5)
        for position in range(max(1, CAPACITY - 1))
    ]
    before = warm["tally"].units
    first = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    first_cost = warm["tally"].units - before
    before = warm["tally"].units
    second = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    second_cost = warm["tally"].units - before
    out.append(
        ("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3), "<=", 0.05)
    )
    wrong = sum(
        1
        for spec, rows in zip(warm_specs, second)
        if rows != reference_rows(reference, spec)
    )
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.open_batch(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        large_scores.append(
            f1(pipeline.ask(large, spec)["rows"], reference_rows(large_reference, spec))
        )
    out.append(("tenfold overlap", round(sum(large_scores) / len(large_scores), 4), ">=", 0.95))
    out.append(("tenfold units", large["tally"].units, "<=", LIMITS["large"]))

    memory_lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.open_batch(memory_lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.ask(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", LIMITS["peak"]))

    faulty = pipeline.open_batch(bad_lines())
    out.append(("faulty refused", pipeline.summary(faulty)["rejected"], "==", BAD))

    probe = pipeline.open_batch(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            answer = pipeline.ask(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.open_batch(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.open_batch(make_lines(23, CORPUS), capacity=CAPACITY)
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1))

    restored = index.deserialize(data)
    mismatch = 0
    for spec in make_specs(33, 6):
        if query.run(restored, cache.Memo(4), spec) != reference_rows(reference, spec):
            mismatch += 1
    out.append(("roundtrip mismatch", mismatch, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    try:
        measured = readings()
    except Exception as exc:  # pragma: no cover - a shipped build may raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit), "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())

