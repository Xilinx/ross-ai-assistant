# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Measurement harness for pdm-what-if-analysis.

Load it with an ordinary import: put this skill's scripts folder on sys.path, then
`from pdm_helpers import *`. Every function takes the project (or a resource) as an
argument, so nothing here needs the autoloaded pytasks names.

Everything here is device-agnostic: anything device-specific is DISCOVERED and
returned, so the caller can report it. Power values that are not numbers are returned
as None. snapshot() and restore() skip records that cannot be written back and report
them in 'excluded'.
"""

import json
import time

# Fields whose name ends with this are model OUTPUTS, never controls.
POWER_SUFFIX = "_power"


# ----------------------------------------------------------------- power reading

def power_read_path(prj):
    """Decide how total power must be read on THIS device.

    On some devices the scalar attributes are a genuine 0.0 float rather than null.
    No null-guard catches that, and it renders as a plausible 0.00 W. Prefer the
    summary whenever the scalar is exactly zero and a summary total is not.
    """
    try:
        scalar = float(prj.total_power)
    except Exception:
        scalar = 0.0
    if scalar != 0.0:
        return "scalar"
    for name in prj.summary_names:
        try:
            vals = prj.get_summary(name).get_values()
        except Exception:
            continue
        if _first_number(vals) not in (None, 0.0):
            return "summary"
    return "scalar"


def _first_number(obj):
    """Pull the first parseable number out of a summary table.

    Summary cells can be formatted STRINGS ('1.680 W'), not floats.
    """
    if isinstance(obj, (int, float)):
        return float(obj)
    if isinstance(obj, str):
        for tok in obj.replace(",", " ").split():
            try:
                return float(tok)
            except ValueError:
                continue
        return None
    if isinstance(obj, dict):
        for v in obj.values():
            n = _first_number(v)
            if n is not None:
                return n
    if isinstance(obj, (list, tuple)):
        for v in obj:
            n = _first_number(v)
            if n is not None:
                return n
    return None


def _nn(x, places=4):
    """Round, but map None and NaN to None. NaN != NaN is the only portable test."""
    if x is None or (isinstance(x, float) and x != x):
        return None
    return round(x, places)


def totals(prj, path="scalar"):
    """Total/static/dynamic, with null - not zero - where a device has no split."""
    if path == "scalar":
        t = float(prj.total_power)
        try:
            s = float(prj.static_power)
            d = float(prj.dynamic_power)
        except Exception:
            s = d = None
        if s == 0.0 and d == 0.0 and t != 0.0:
            s = d = None
        # NaN becomes null here, at the one place power enters this harness.
        # After a set_values that raised, the engine can report NaN until the next
        # successful write. Two reasons it must not travel: json.dump writes a bare
        # NaN token, which JSON.parse rejects outright, so one unlucky sweep would
        # leave a dashboard that does not open at all; and null already means
        # "not known" everywhere downstream, where NaN means nothing.
        return {"total_w": _nn(t), "static_w": _nn(s), "dynamic_w": _nn(d)}
    total = static = None
    for name in prj.summary_names:
        try:
            vals = prj.get_summary(name).get_values()
        except Exception:
            continue
        for key, cell in (vals or {}).items():
            k = str(key).lower()
            n = _first_number(cell)
            if n is None:
                continue
            if total is None and "total" in k:
                total = n
            if static is None and "static" in k:
                static = n
    if total is None:
        total = float(prj.total_power)
    return {"total_w": _nn(total),
            "static_w": _nn(static),
            "dynamic_w": None if (static is None or _nn(total) is None)
                         else _nn(total - static)}


# ------------------------------------------------------- capability & fingerprint

def populated(prj):
    """{'block/resource': record_count} for everything that carries records.

    A FRESH project has every PL table empty; an IMPORT populates them. Any fact
    gathered on a fresh project does not describe an import.
    """
    out = {}
    for b in prj.block_names:
        try:
            blk = prj.get_block(b)
        except Exception:
            continue
        for rn in blk.resource_names:
            try:
                n = len(blk.get_resource(rn).record_names)
            except Exception:
                continue
            if n:
                out["%s/%s" % (b, rn)] = n
    return out


def capability_signature(prj):
    """Canonical identity of this device's exposed surface. Computed, never looked up -
    a lookup table is the hardcoded block list this exists to replace."""
    return "+".join(sorted(populated(prj)))


def writable_map(prj, keys=None):
    """{'block/resource': {'writable': [...], 'readonly': [...], 'types': {field: type}}}

    Field types are NOT inferable from the name: the same concept wants a float on one
    device and a string on another. Read a current value and match its type.
    """
    out = {}
    for key in (keys or populated(prj)):
        b, rn = key.split("/", 1)
        try:
            res = prj.get_block(b).get_resource(rn)
            recs = list(res.record_names)
            if not recs:
                continue
            r0 = recs[0]
            allv = res.get_values(record_names=[r0])[r0]
            wr = res.get_values(writable_only=True).get(r0, {})
        except Exception:
            continue
        writable = [f for f in sorted(wr) if not f.endswith(POWER_SUFFIX)]
        out[key] = {
            "writable": writable,
            "readonly": sorted(f for f in allv if f not in wr),
            "types": {f: type(allv[f]).__name__ for f in writable if f in allv},
            "records": len(recs),
        }
    return out


def fingerprint(prj, path="scalar"):
    """The baseline is a STRUCTURE, not a number.

    Watts alone miss ghost records, which draw 0 W. Record counts alone miss value
    drift. Both are required, and they fail in opposite directions.
    """
    t = totals(prj, path)
    blocks = {}
    for name in prj.summary_names:
        if "dynamic" not in name:
            continue
        try:
            for k, v in (prj.get_summary(name).get_values() or {}).items():
                n = _first_number(v)
                if n:
                    blocks[str(k)] = round(n, 4)
        except Exception:
            pass
    return {"total_w": t["total_w"], "static_w": t["static_w"],
            "blocks_w": blocks, "record_counts": populated(prj)}


def _unreadable(x):
    """True when a watt figure is not a number: None, or a float NaN.

    totals() already maps NaN to None, so in practice this sees None -- but a block
    figure can come straight from a summary cell, and both spellings of "no number"
    must take the same branch. Never compare one with a tolerance; see fp_diff.
    """
    return x is None or (isinstance(x, float) and x != x)


def fp_diff(a, b, tol):
    """Differences beyond tolerance. Counts compare exactly; watts compare with tol.

    NaN is reported as a difference rather than compared. After a set_values that
    raised, this engine can leave the power scalars reading NaN until the next
    successful write -- and every comparison against NaN is False, so a plain
    `abs(x - y) > tol` would conclude the model had not changed at the exact moment
    its power had become unreadable. That is the one wrong answer this function
    must never give: it is the check that decides whether a sweep's restore worked.
    """
    out = []
    if _unreadable(a["total_w"]) or _unreadable(b["total_w"]):
        out.append("total_w unreadable: %r -> %r" % (a["total_w"], b["total_w"]))
    elif abs((a["total_w"] or 0) - (b["total_w"] or 0)) > tol:
        out.append("total_w %.4f -> %.4f" % (a["total_w"], b["total_w"]))
    for k in sorted(set(a["record_counts"]) | set(b["record_counts"])):
        x, y = a["record_counts"].get(k), b["record_counts"].get(k)
        if x != y:
            out.append("records %s %r -> %r" % (k, x, y))
    for k in sorted(set(a["blocks_w"]) | set(b["blocks_w"])):
        x, y = a["blocks_w"].get(k, 0.0), b["blocks_w"].get(k, 0.0)
        if _unreadable(x) or _unreadable(y):
            out.append("block %s unreadable: %r -> %r" % (k, x, y))
        elif abs(x - y) > tol:
            out.append("block %s %.4f -> %.4f" % (k, x, y))
    return out


# ------------------------------------------------------------- snapshot / restore

def _range_of(v):
    """[lo, hi] when v is a two-number range, else None."""
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return [float(v[0]), float(v[1])]
    return None


def legal_ranges(res, fields):
    """Legal ranges of numeric fields, from the engine.

    The engine reports valid values in one of two shapes: keyed by field name
    ({field: [lo, hi]}), or keyed by record and then field ({record: {field: [lo, hi]}}),
    as on the NoC frequency record. Both are read. The result maps `field` to its range for
    the first shape and `(record, field)` to its range for the second; use both lookups.
    """
    out = {}
    for f in fields:
        try:
            got = res.get_valid_values(field_names=[f])
        except Exception:
            continue
        if not isinstance(got, dict):
            continue
        r = _range_of(got.get(f))
        if r is not None:
            out[f] = r
        for rec, row in got.items():
            if isinstance(row, dict):
                r = _range_of(row.get(f))
                if r is not None:
                    out[(rec, f)] = r
    return out


def snapshot(prj, key, fields=None):
    """Capture current values, and separate the records that cannot be written back.

    Behaviours of an imported model that this handles:

    1. Values come back ROUNDED, so writeback is never exact. Compare against a stated
       tolerance, not against zero.

    2. THE IMPORTER ACCEPTS VALUES THE WRITE PATH REJECTS. An imported record can hold a
       value outside its field's declared range (a toggle_rate above 1.0, say). Writing
       it back raises, and a rejected batch applies none of its values - so a sweep would
       complete, the restore would raise, and the model would be left sitting at the
       swept value.

    Such records are therefore excluded from both the sweep and the restore, and
    returned under 'excluded' so the caller can record them in gaps[] rather than
    silently leaving them out.

    3. SOME RECORDS ARE ENGINE-OWNED AND READ-ONLY. An IP block creates records of its
    own (a transceiver record made for a PCIe link, say) that reject every write.
    Writability is per record AND per field, so it is read from the engine with
    get_values(writable_only=True) rather than inferred from the resource. A record with
    no writable field among the requested ones is excluded with reason 'read_only';
    a record with some is captured for only those fields. Without this a measurement of
    the write cost raised on the first engine-owned record it met.

    Returns {'values': {record: {field: value}}, 'excluded': [ {...}, ... ]}
    """
    b, rn = key.split("/", 1)
    res = prj.get_block(b).get_resource(rn)
    names = list(res.record_names)
    probe = res.get_values(record_names=[names[0]])[names[0]] if names else {}
    want = [f for f in (fields or probe) if f in probe and not f.endswith(POWER_SUFFIX)]
    ranges = legal_ranges(res, want)

    try:
        writable = res.get_values(writable_only=True)
    except Exception:
        writable = None     # cannot ask: fall back to range checks alone, as before

    values, excluded = {}, []
    for r in names:
        row = res.get_values(record_names=[r])[r]
        keep, bad = {}, None
        w = None if writable is None else set((writable.get(r) or {}))
        if w is not None and not any(f in w for f in want if f in row):
            excluded.append({"record": r, "reason": "read_only",
                             "detail": "no writable field among those requested"})
            continue
        for f in want:
            if f not in row:
                continue
            if w is not None and f not in w:
                continue
            v = row[f]
            lo_hi = ranges.get((r, f)) or ranges.get(f)
            if lo_hi is not None:
                try:
                    n = float(v)
                except (TypeError, ValueError):
                    n = None
                if n is not None and not (lo_hi[0] <= n <= lo_hi[1]):
                    bad = {"record": r, "reason": "out_of_range", "field": f, "value": v,
                           "legal_range": lo_hi}
                    break
            keep[f] = v
        if bad:
            excluded.append(bad)
        elif keep:
            values[r] = keep
    return {"values": values, "excluded": excluded}


def restore(prj, key, snap, fields=None):
    """Write captured values back in ONE call per resource.

    A rejected batch applies none of its values, in both the multi-record and
    multi-field shapes: an invalid entry discards the whole batch. That is a safety
    feature only because snapshot() has already removed the records whose values the
    write path would reject - otherwise one of them silently strands the whole restore.
    """
    b, rn = key.split("/", 1)
    res = prj.get_block(b).get_resource(rn)
    values = snap["values"] if isinstance(snap, dict) and "values" in snap else snap
    payload = {r: {f: v for f, v in row.items() if fields is None or f in fields}
               for r, row in values.items()}
    if payload:
        try:
            res.set_values(payload)
        except Exception:
            # One entry the write path rejects discards the whole batch. Write record by
            # record so everything that can be put back is, then say which could not be.
            failed = []
            for r, row in payload.items():
                try:
                    res.set_values({r: row})
                except Exception as e:
                    failed.append("%s (%s)" % (r, str(e).strip().splitlines()[-1][:120]))
            if failed:
                raise RuntimeError("could not restore %d record(s) of %s: %s"
                                   % (len(failed), key, "; ".join(failed)))
    return res


def sweepable_records(snap):
    """The records a sweep may touch: exactly those that can be put back."""
    values = snap["values"] if isinstance(snap, dict) and "values" in snap else snap
    return list(values)


def refetch(prj, key):
    """Re-fetch a resource handle.

    After prj.reset(), and on some releases after select_part() or a write to
    prj.process, every previously fetched block and resource handle is invalid. A write
    through one raises "Invoked API with an invalid python object", which does not name
    the handle. Fetch the handle again after such a call.
    """
    b, rn = key.split("/", 1)
    return prj.get_block(b).get_resource(rn)


# ------------------------------------------------------------------- cost model

def measure_cost(prj, key, field, values, path="scalar"):
    """Time real points on THIS model, then size the chunk from the measurement.

    Cost scales with model size, not axis count: a large import can cost several
    times as much per point as a small one, so a constant would be wrong for most
    designs. Reads are effectively free; the write is what costs, and it costs per
    CALL, not per record.
    """
    res = refetch(prj, key)
    snap = snapshot(prj, key, [field])
    recs = sweepable_records(snap)[:1]
    if not recs:
        return {"seconds_per_point": None, "sample_points": 0,
                "skipped": "no restorable record in %s to time against" % key}
    t0 = time.time()
    for v in values:
        res.set_values({recs[0]: {field: v}})
        _ = totals(prj, path)["total_w"]
    elapsed = time.time() - t0
    restore(prj, key, snap, [field])
    per = elapsed / max(1, len(values))
    return {"seconds_per_point": round(per, 4), "sample_points": len(values)}


def points_per_call(seconds_per_point, execution_limit_s=600.0, margin=0.5):
    """Half the limit by default, so an interrupted chunk is cheap rather than fatal."""
    return max(1, int((execution_limit_s * margin) / max(1e-6, seconds_per_point)))


# -------------------------------------------------------------- sweep & interaction

def sweep_axis(prj, key, field, stops, path="scalar", tol=0.005):
    """Measure one axis, restore, and prove the baseline returned.

    Returns stops with total/static/dynamic, plus the residual drift and whether it
    stayed inside tolerance. A drifted axis is KEPT and flagged, not dropped - but
    every number derived from it is suspect.
    """
    res = refetch(prj, key)
    snap = snapshot(prj, key, [field])
    recs = sweepable_records(snap)
    if not recs:
        return {"stops": [], "drift_w": 0.0, "clean": True,
                "excluded": snap["excluded"],
                "skipped": "no record in %s can be written back, so none may be swept" % key}
    base = totals(prj, path)["total_w"]
    out = []
    try:
        for x in stops:
            res.set_values({r: {field: x} for r in recs})
            got = res.get_values(field_names=[field], record_names=[recs[0]])[recs[0]][field]
            t = totals(prj, path)
            out.append({"x": x, "label": str(x), "total_w": t["total_w"],
                        "static_w": t["static_w"], "dynamic_w": t["dynamic_w"],
                        "readback": got})
    finally:
        restore(prj, key, snap, [field])
    drift = round(totals(prj, path)["total_w"] - base, 4)
    return {"stops": out, "drift_w": drift, "clean": abs(drift) <= tol,
            "excluded": snap["excluded"], "records_swept": len(recs)}


def interaction(prj, setters, a, b, path="scalar"):
    """How far a pair departs from simply adding up.

    interaction = W(AB) - [W(A) + W(B) - W(base)]

    Costs ONE measured point per pair, because W(A) and W(B) are already known from the
    single-axis sweeps. Pairs above the threshold must be gridded together; pairs below
    it can be added.
    """
    base = totals(prj, path)["total_w"]
    setters[a["id"]](a["x"])
    w_a = totals(prj, path)["total_w"]
    setters[a["id"]](a["base_x"])
    setters[b["id"]](b["x"])
    w_b = totals(prj, path)["total_w"]
    setters[a["id"]](a["x"])
    w_ab = totals(prj, path)["total_w"]
    setters[a["id"]](a["base_x"])
    setters[b["id"]](b["base_x"])
    additive = w_a + w_b - base
    return {"pair": "%s x %s" % (a["id"], b["id"]),
            "measured_w": round(w_ab, 4),
            "additive_w": round(additive, 4),
            "interaction_w": round(w_ab - additive, 4)}


def cluster_axes(pairs, threshold_w):
    """Group axes that interact into clusters; everything else stays a singleton.

    Union-find over pairs above the threshold. Fold a borderline pair in and the grid
    multiplies, so the threshold is a real decision and must be reported.
    """
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        parent[find(x)] = find(y)

    for p in pairs:
        a, b = p["pair"].split(" x ")
        find(a), find(b)
        if abs(p["interaction_w"]) > threshold_w:
            union(a, b)
    groups = {}
    for node in parent:
        groups.setdefault(find(node), []).append(node)
    return [{"id": "cluster-%d" % i, "axes": sorted(v)}
            for i, v in enumerate(sorted(groups.values(), key=lambda g: sorted(g)))]


def fill_grid(prj, cluster, axis_stops, setters, grid, path="scalar", limit=None):
    """Fill a cluster's grid in RESUMABLE chunks.

    `grid` is bound by the caller and survives across calls. Keys already present are
    skipped, so an interrupted pass resumes instead of restarting. A grid built inside
    one call is all-or-nothing; filled this way it degrades.

    Writes each axis only when its index changes, cheapest axis innermost - the write
    is the cost, so a properly nested loop is worth more than any other optimisation.
    """
    axes = cluster["axes"]
    counts = [len(axis_stops[a]) for a in axes]
    total = 1
    for c in counts:
        total *= c

    def key_of(idx):
        return "-".join(str(i) for i in idx)

    def decode(n):
        idx = []
        for c in reversed(counts):
            idx.append(n % c)
            n //= c
        return list(reversed(idx))

    prev = None
    done = 0
    for n in range(total):
        idx = decode(n)
        k = key_of(idx)
        if k in grid:
            continue
        if limit is not None and done >= limit:
            break
        for pos, a in enumerate(axes):
            if prev is None or idx[pos] != prev[pos]:
                setters[a](axis_stops[a][idx[pos]])
        t = totals(prj, path)
        grid[k] = {"total_w": t["total_w"], "static_w": t["static_w"],
                   "dynamic_w": t["dynamic_w"]}
        prev = idx
        done += 1
    return {"filled": done, "have": len(grid), "want": total,
            "complete": len(grid) == total}


# ------------------------------------------------------------------ safety rails

def clamp_tj(prj, value):
    """max_junction_temperature is ADVISORY. PDM accepts values far outside it and
    returns nonsense - very large totals, or negative power - warning only through the
    MCP reply's warnings array. Clamp here; PDM will not."""
    lo, hi = 0.0, float(prj.max_junction_temperature)
    return max(lo, min(hi, float(value)))


def utilisation_sane(prj, block):
    """Utilisation beyond what the part has is accepted and priced. The guard exists
    but nothing pushes it at you, so ask explicitly."""
    try:
        s = prj.get_block(block).get_summary("utilization").get_values()
    except Exception:
        return None
    bad = []
    for k, row in (s or {}).items():
        used = _first_number(row.get("used") if isinstance(row, dict) else None)
        avail = _first_number(row.get("available") if isinstance(row, dict) else None)
        if used is not None and avail not in (None, 0.0) and used > avail:
            bad.append("%s %s > %s" % (k, used, avail))
    return bad


# ------------------------------------------------------------- clocks and rails

def _flatten_strings(obj):
    """Every string in a nested valid-values reply, in order."""
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _flatten_strings(v)]
    if isinstance(obj, (list, tuple)):
        return [s for v in obj for s in _flatten_strings(v)]
    return []


def clock_ref(res, name, field="clock_freq"):
    """The formatted reference string for clock `name`, as the engine itself lists it.

    The string looks like '300.000 MHz (clk_core)'. A bare float, or a string you build,
    is accepted by the write and prices at about nothing, so the only safe source is the
    resource's own valid values. Returns None when the engine does not list the clock -
    which means it was not created, or the resource takes no clock; say so, do not guess.
    """
    try:
        legal = _flatten_strings(res.get_valid_values(field_names=[field]))
    except Exception:
        return None
    tag = "(%s)" % name
    for s in legal:
        if s.rstrip().endswith(tag):
            return s
    return None


def table_of(summary):
    """A summary keyed by row name, as the engine returns the rail tables, as the
    {columns, rows} shape power_data.json carries. Column names are the engine's own, so
    a device with different columns fills the same shape."""
    if not summary:
        return None
    first = next(iter(summary.values()))
    cols = list(first.keys()) if isinstance(first, dict) else ["value"]
    rows = []
    for name, rec in summary.items():
        vals = [rec.get(c) for c in cols] if isinstance(rec, dict) else [rec]
        rows.append([name] + [v if isinstance(v, (int, float, str)) or v is None else str(v)
                              for v in vals])
    return {"columns": ["name"] + cols, "rows": rows}


def read_rails(prj):
    """The `rails` object for power_data.json.

    A part with no power design returns None from get_power_design(); that is a gap, and
    it must never come out as an empty table or a zero.
    """
    try:
        pd = prj.get_power_design()
    except Exception as e:
        return {"available": False, "note": "power design not readable: %s" % e}
    if pd is None:
        return {"available": False, "note": "this part has no power design"}
    out = {"available": True, "consolidation": None, "characteristics": None,
           "delivery": None, "note": ""}
    try:
        out["consolidation"] = str(pd.power_rail_consolidation)
    except Exception:
        pass
    for key, name in (("characteristics", "power_rail_characteristics"),
                      ("delivery", "power_delivery_design")):
        try:
            out[key] = table_of(pd.get_summary(name).get_values())
        except Exception as e:
            out["note"] += "%s unreadable: %s. " % (name, e)
    if not (out["characteristics"] and out["delivery"]):
        out["available"] = False
        out["note"] = (out["note"] or "the power design returned no rows").strip()
    return out


# ----------------------------------------- the model, recorded so it can be replayed

MODEL_STEPS = []


def record_step(code):
    """Record a statement that has just run without raising, so power_model.py repeats it.

    Run the statement as ordinary code in the call, then pass the same text here once it
    has succeeded. A statement that raised is never recorded, and a read is not a step, so
    the script holds only what worked. The text must be valid Python; the replay of
    power_model.py in a fresh engine then proves the record rebuilds the model.
    """
    import ast
    ast.parse(code)
    MODEL_STEPS.append(code.rstrip("\n"))
    return len(MODEL_STEPS)


def write_model_script(path, part, tail="print('TOTAL', prj.total_power)"):
    """Write MODEL_STEPS as a standalone script that rebuilds the model and prints its total.

    The script uses the autoloaded pytasks names (new_project, ...), so it runs under the
    same launcher the estimate ran under. REPLAY_DIR, when the caller sets it, is where
    the rebuilt project is written.
    """
    import os
    lines = [
        "# power_model.py - rebuilds the estimate step by step; run it under the PDM launcher.",
        "# Every line below ran, in this order, against the live model.",
        "import os",
        "_dir = globals().get('REPLAY_DIR', os.getcwd())",
        "prj = new_project(os.path.join(_dir, 'replay'), part=%r)" % part,
    ] + MODEL_STEPS + [tail, ""]
    with open(path, "w") as fh:
        fh.write("\n".join(lines))
    return len(MODEL_STEPS)


def write_baseline_text(prj, path):
    """Write PDM's text report of the current model at exactly `path`, e.g. baseline.txt.

    export_text adds the extension of its format, so asking for baseline.txt leaves
    baseline.txt.pwr behind. This renames that file to the requested name, so the
    required file name exists whichever way the engine named it, and raises if no
    non-empty file came out.
    """
    import os
    prj.export_text(path, overwrite=True)
    produced = path + ".pwr"
    if os.path.isfile(produced):
        os.replace(produced, path)
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise RuntimeError("no text report was written at %s" % path)
    return path


# ------------------------------------------------------------------ a .pdmx on PDM 2026.1

def pdmx_to_xpe(pdmx_path, xpe_path):
    """Write the Report Power data a .pdmx carries to `xpe_path` and return that path.

    A .pdmx is a ZIP archive holding exactly one .xml file, and that file is the same
    Report Power data an .xpe holds. PDM 2026.2 and later import a .pdmx directly with
    new_project(pdmx_file=...). PDM 2026.1 imports the .xpe form only, so on 2026.1 unpack
    it with this and import `xpe_path` with new_project(xpe_file=...): the model is the one
    the .xpe from the same Report Power run gives. Raises, as PDM does, when the archive
    does not hold exactly one .xml file.
    """
    import shutil
    import zipfile
    with zipfile.ZipFile(pdmx_path) as z:
        members = [n for n in z.namelist() if n.lower().endswith(".xml")]
        if len(members) != 1:
            raise ValueError("%s holds %d .xml files; a .pdmx holds exactly one"
                             % (pdmx_path, len(members)))
        with z.open(members[0]) as src, open(xpe_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
    return xpe_path


# ------------------------------------------------------------------ the export's own total

def xpe_reported_total(path, model_total_w=None):
    """The total an .xpe export claims for itself, in watts, or None if it carries none.

    A Report Power export lists one <SOURCE> per supply rail with the power that rail
    draws; the sum is the export's own rail-power figure, which the model is checked
    against. It is not guaranteed to equal the model's on-chip total (it can differ by
    several percent), so the audit reports the difference and never tunes to it.

    Units: exports differ. Vivado 2026.1 writes amperes and watts (a rail at 0.8 V drawing
    5.0 A carries power="3.9978"); other exports write milliamperes and milliwatts. When some
    exports give voltage, icc and iccq without the power, the power is derived as
    voltage x (icc + iccq), in the units of the currents. The file does not say which unit it
    uses, so pass the model's total as `model_total_w`: a sum that is 300 to 3000 times larger
    than the model's total is read as milliwatts and returned in watts. Anything closer is
    returned as it is, so a real difference between the export and the model is never hidden.
    Parsed with a pattern, not an XML parser: an export can carry duplicate attributes, which
    breaks strict parsing.
    """
    import re
    with open(path, errors="replace") as fh:
        text = fh.read()
    total, seen = 0.0, 0
    for tag in re.findall(r"<SOURCE\b[^>]*>", text):
        a = dict(re.findall(r'(\w+)="([^"]*)"', tag))
        try:
            if "power" in a:
                p = float(a["power"])
            else:
                p = float(a["voltage"]) * (float(a["icc"]) + float(a["iccq"]))
        except (KeyError, ValueError):
            continue
        total += p
        seen += 1
    if not seen:
        return None
    if model_total_w and model_total_w > 0 and 300.0 <= total / model_total_w <= 3000.0:
        total /= 1000.0                         # the export is in milliwatts
    return round(total, 3)
