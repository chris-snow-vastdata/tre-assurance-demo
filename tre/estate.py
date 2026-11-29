"""Across outputs: differencing within a project, duplicates across the airlock, and what a rules change sends back.

Differencing needs two outputs: two population totals from the same project that differ by fewer than the
threshold reveal the small group between them, so both are flagged.
"""
from __future__ import annotations

from pathlib import Path

from . import assess as assess_mod, policy

FINDING = "differencing"


def assess_folder(root: Path, guide_version: str | None = None) -> dict[str, dict]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.name.startswith("."):
            key = str(p.relative_to(root))
            out[key] = assess_mod.assess(p, key, guide_version)
    link(out, lambda k: root / k, guide_version)
    return out


def link(assessments: dict[str, dict], path_of, guide_version: str | None = None) -> list[str]:
    """Add differencing and duplicate findings across outputs; returns the keys it changed."""
    g = policy.guide(guide_version)
    rule = g["by_id"]["OC-05"]
    changed = set()
    totals = {}
    for k, a in assessments.items():
        if a["extraction"]["quality"] == "complete" and a["object"]["format"] == "csv":
            t = assess_mod.single_total(path_of(k))
            if t:
                totals[k] = t
    for k, (label, n) in totals.items():
        for k2, (label2, n2) in totals.items():
            if k2 == k or assessments[k].get("project") != assessments[k2].get("project"):
                continue
            d = abs(n - n2)
            if 0 < d < rule["threshold"]:
                a = assessments[k]
                if "OC-05" not in a["recommended"]["rules"]:
                    ev = [{"loc": "row 1", "text": f"{label}: {n:,}", "match": f"{n:,}"},
                          {"loc": k2, "text": f"{label2}: {n2:,}", "match": f"{n2:,}"}]
                    a["rule_hits"].append({"rule": "OC-05", "outcome": rule["outcome"], "evidence": ev, "count": 1})
                    a["recommended"]["rules"].append("OC-05")
                    a["recommended"]["outcome"] = policy.highest([a["recommended"]["outcome"], rule["outcome"]])
                    a["findings"].append({"type": FINDING, "detail": f"{rule['topic']}: with {k2}, the difference is {d} "
                                          f"people. {rule['advice']}", "evidence": ev})
                    _redo_declared(a)
                    changed.add(k)
    by_sha = {}
    for k, a in assessments.items():
        by_sha.setdefault(a["object"]["sha256"], []).append(k)
    for keys in by_sha.values():
        for k in keys if len(keys) > 1 else []:
            others = sorted(o for o in keys if o != k)
            a = assessments[k]
            if a.get("duplicates") != others:
                a["duplicates"] = others
                a["findings"] = [f for f in a["findings"] if f["type"] != "duplicate"] + [
                    {"type": "duplicate", "detail": "the same bytes were also requested at " + ", ".join(others)}]
                changed.add(k)
    for k in changed:
        a = assessments[k]
        a["findings"].sort(key=lambda f: -assess_mod.SEVERITY.get(f["type"], 0))
        a["severity"] = max((assess_mod.SEVERITY.get(f["type"], 0) for f in a["findings"]), default=0)
    return sorted(changed)


def _redo_declared(a: dict) -> None:
    """After a cross-output rule raises the recommendation, the researcher's declaration may now disagree."""
    dec, rec = a.get("observed_outcome"), a["recommended"]["outcome"]
    a["findings"] = [f for f in a["findings"] if f["type"] not in ("consistent", "checks-disagree")]
    if dec and policy.rank(rec) > policy.rank(dec):
        a["findings"].append({"type": "checks-disagree", "detail": f"the researcher declared it {policy.name(dec).lower()}; "
                              f"the rules recommend {policy.name(rec).lower()}",
                              "evidence": [{"loc": d["loc"], "text": d["text"]} for d in a["observed"]]})


def needs_reassessment(rec: dict, current_sha256: str, current_guide: str) -> str | None:
    a = rec.get("assessment")
    if not a:
        return "never checked"
    if a["object"]["sha256"] != current_sha256:
        return "the output changed"
    if a["guide_version"] != current_guide:
        old, new = policy.guide(a["guide_version"]), policy.guide(current_guide)
        changed = [r["id"] for r in new["rules"] if {k: v for k, v in r.items()} != old["by_id"].get(r["id"])]
        return f"rules {current_guide} change {', '.join(changed)}" if changed else None
    return None
