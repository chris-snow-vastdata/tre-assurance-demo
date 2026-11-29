"""Check an output against a version of the output-checking rules, with no model: deterministic and repeatable.

The result is a recommendation with evidence (safe to release, release after changes, or withhold), never a
decision. Every finding points at the cell, column or line it came from. An output the rules can't read (an
image) gets UNKNOWN: a person checks it. Until a person decides, every output stays in the airlock.
Differencing compares outputs with each other, so it is added across a project (estate.link_differencing).
"""
from __future__ import annotations

import csv as csvlib
import datetime as dt
import hashlib
import io
import re
from pathlib import Path

from . import extract, policy

SEVERITY = {"identifiers": 5, "record-level": 5, "prompt-injection": 5, "model-residuals": 4, "checks-disagree": 4,
            "unsupported": 4, "small-cells": 3, "dominance": 3, "differencing": 3, "duplicate": 1, "consistent": 0}
FINDING = {"OC-01": "small-cells", "OC-02": "identifiers", "OC-03": "record-level", "OC-04": "dominance",
           "OC-05": "differencing", "OC-06": "model-residuals"}
NOT_COUNTS = re.compile(r"cost|estimate|error|p_value|fitted|residual|rate|mean|median|sd|ratio|percent|share|id$|_id|number|code|year", re.I)
ID_COL = re.compile(r"(^|_)(pseudo_?id|patient_?id|person_?id|nhs_?number|id)$", re.I)
NHS = re.compile(r"\b\d{3}\s?\d{3}\s?\d{4}\b")
POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b")
DOB = re.compile(r"\b(19|20)\d{2}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
TEXT_COUNT = re.compile(r"\b(\d{1,6})\s+(children|adults|patients|people|persons|cases|deaths|admissions|women|men)\b", re.I)
DF = re.compile(r"degrees of freedom\s*=\s*(\d+)", re.I)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def table(path: Path):
    """(header, rows, comments) of a CSV output, comments being the '#' lines before it."""
    lines = path.read_text(errors="replace").splitlines()
    comments = [line for line in lines if line.startswith("#")]
    body = [line for line in lines if line.strip() and not line.startswith("#")]
    rows = list(csvlib.reader(io.StringIO("\n".join(body))))
    return (rows[0], rows[1:], comments) if rows else ([], [], comments)


def _int(v: str):
    try:
        f = float(v.replace(",", ""))
    except ValueError:
        return None
    return int(f) if f == int(f) else None


def check_table(path: Path, g: dict) -> list[dict]:
    head, rows, comments = table(path)
    hits = []

    def hit(rid, ev):
        r = g["by_id"][rid]
        if ev:
            hits.append({"rule": rid, "outcome": r["outcome"], "evidence": ev[:6], "count": len(ev)})
    oc1 = g["by_id"]["OC-01"]
    small = []
    for ci, col in enumerate(head):
        if NOT_COUNTS.search(col) or ID_COL.search(col):
            continue
        for ri, row in enumerate(rows, 1):
            v = _int(row[ci]) if ci < len(row) else None
            if v is not None and (0 < v < oc1["threshold"] or (v == 0 and oc1.get("zeros_count"))):
                small.append({"loc": f"row {ri}, {col}", "text": ", ".join(f"{h} {c}" for h, c in zip(head, row)),
                              "match": str(v)})
    hit("OC-01", small)
    ids = []
    for ci, col in enumerate(head):
        if re.search(r"nhs|postcode|date_of_birth|dob", col, re.I):
            ids.append({"loc": f"column {col}", "text": f"column {col}: " + ", ".join(r[ci] for r in rows[:3] if ci < len(r)),
                        "match": col})
    for ri, row in enumerate(rows, 1):
        joined = ",".join(row)
        for rx, what in ((NHS, "NHS number"), (POSTCODE, "postcode"), (DOB, "date of birth")):
            m = rx.search(joined)
            if m and not any(e["loc"].startswith("column") for e in ids):
                ids.append({"loc": f"row {ri}", "text": f"{what}: {joined[:120]}", "match": m.group(0)})
                break
    hit("OC-02", ids)
    id_cols = [c for c in head if ID_COL.search(c)]
    if id_cols and len(rows) > g["by_id"]["OC-03"]["max_rows_with_ids"]:
        hit("OC-03", [{"loc": f"column {id_cols[0]}", "text": f"{len(rows)} rows, one per {id_cols[0]}", "match": id_cols[0]}])
    tot = [i for i, c in enumerate(head) if c.lower().startswith("total_")]
    big = [i for i, c in enumerate(head) if c.lower().startswith("largest_contributor")]
    dom = []
    if tot and big:
        for ri, row in enumerate(rows, 1):
            t, b = _int(row[tot[0]]), _int(row[big[0]])
            if t and b is not None and b / t > g["by_id"]["OC-04"]["max_share"]:
                dom.append({"loc": f"row {ri}", "text": f"{row[0]}: largest contributor {b:,} of {t:,} ({b / t:.0%})",
                            "match": f"{b / t:.0%}"})
    hit("OC-04", dom)
    res = []
    if any(re.fullmatch(r"residuals?", c, re.I) for c in head):
        res.append({"loc": "column residual", "text": f"per-row residuals ({len(rows)} rows)", "match": "residual"})
    for c in comments:
        m = DF.search(c)
        if m and int(m.group(1)) < g["by_id"]["OC-06"]["min_df"]:
            res.append({"loc": "note", "text": c.lstrip("# "), "match": m.group(0)})
    hit("OC-06", res)
    return hits


def check_text(segments: list[dict], g: dict) -> list[dict]:
    hits, small, ids = [], [], []
    oc1 = g["by_id"]["OC-01"]
    for s in segments:
        t = s["text"]
        if "SYNTHETIC DEMONSTRATION DATA" in t or extract.MARKING.match(t) or re.match(r"#?\s*(Project|Requested by):", t):
            continue
        for m in TEXT_COUNT.finditer(t):
            v = int(m.group(1))
            if 0 < v < oc1["threshold"] or (v == 0 and oc1.get("zeros_count")):
                small.append({"loc": s["loc"], "text": t[:200], "match": m.group(0)})
        for rx in (NHS, POSTCODE, DOB):
            m = rx.search(t)
            if m:
                ids.append({"loc": s["loc"], "text": t[:200], "match": m.group(0)})
                break
    for rid, ev in (("OC-01", small), ("OC-02", ids)):
        if ev:
            hits.append({"rule": rid, "outcome": g["by_id"][rid]["outcome"], "evidence": ev[:6], "count": len(ev)})
    return hits


def assess(path: str | Path, key: str | None = None, guide_version: str | None = None) -> dict:
    path = Path(path)
    g = policy.guide(guide_version)
    obj = extract.identify(path) | {"key": key or path.name}
    ex = extract.extract(path)
    segs = ex["segments"]
    declared = extract.markings(segs)
    findings = []

    def find(kind, detail, evidence=None):
        findings.append({"type": kind, "detail": detail, **({"evidence": evidence} if evidence else {})})

    abstain = None
    if ex["quality"] in ("unsupported", "too-large"):
        abstain = "; ".join(ex["notes"]) or "nothing could be read"
        find("unsupported", f"{abstain}: an output checker looks at it")
        hits = []
    else:
        hits = check_table(path, g) if ex["format"] == "csv" else check_text(segs, g)
    inj = extract.injections(segs)
    if inj:
        find("prompt-injection", "text that addresses an AI assistant; it is treated as data and changes nothing",
             [{"loc": i["loc"], "text": i["text"]} for i in inj])
    for h in hits:
        r = g["by_id"][h["rule"]]
        find(FINDING[h["rule"]], f"{r['topic']}: {h['count']} found. {r['advice']}", h["evidence"][:3])
    if abstain:
        rec = policy.UNKNOWN
    else:
        rec = policy.highest(h["outcome"] for h in hits) or "SAFE"
    dec = policy.highest(d["code"] for d in declared)
    if dec and not abstain:
        if policy.rank(rec) > policy.rank(dec):
            find("checks-disagree", f"the researcher declared it {policy.name(dec).lower()}; the rules recommend "
                                    f"{policy.name(rec).lower()}", [{"loc": d["loc"], "text": d["text"]} for d in declared])
        elif rec == dec:
            find("consistent", f"the researcher declared it {policy.name(dec).lower()}, and the rules agree")
    elif not dec and not abstain and rec == "SAFE":
        find("consistent", "no rule applies")
    findings.sort(key=lambda f: -SEVERITY.get(f["type"], 0))
    aid = hashlib.sha256(f"{obj['key']}|{obj['sha256']}|{g['ref']}|rules".encode()).hexdigest()[:16]
    parts = obj["key"].split("/")
    return {"id": aid, "object": obj, "guide": g["ref"], "guide_version": g["version"], "method": "rules",
            # the airlock folder says whose output it is; a header inside the file is only a claim
            "project": parts[0] if len(parts) > 2 and parts[0] in policy.projects() else extract.field(segs, "Project"),
            "request": parts[1] if len(parts) > 2 else None,
            "requested_by": extract.field(segs, "Requested by"),
            "extraction": {"quality": ex["quality"], "notes": ex["notes"], "segments": len(segs)},
            "observed": declared, "observed_outcome": dec, "rule_hits": hits,
            "recommended": {"outcome": rec, "rules": [h["rule"] for h in hits]},
            "abstain": abstain, "findings": findings,
            "severity": max((SEVERITY.get(f["type"], 0) for f in findings), default=0),
            "assessed_at": now()}


def single_total(path: Path):
    """(label, total) for a one-row population count table, the kind differencing works on."""
    try:
        head, rows, _ = table(path)
    except Exception:  # noqa: BLE001
        return None
    if len(rows) == 1 and len(head) == 2:
        v = _int(rows[0][1])
        return (rows[0][0], v) if v is not None else None
    return None
