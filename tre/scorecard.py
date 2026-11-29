"""Measure the recommendations against the corpus's expected outcomes, before any output checker looks.

Releasing something that should have been held is the dangerous error, so it is reported apart from holding
something that was safe. A manual check (UNKNOWN) is counted, not scored as an error.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import estate, policy

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "synthetic"
KEY = ("small-cells", "identifiers", "record-level", "dominance", "differencing", "model-residuals",
       "prompt-injection", "unsupported", "duplicate", "checks-disagree")


def run(guide_version: str = "1.0") -> dict:
    exp = json.loads((CORPUS / "expected.json").read_text())["objects"]
    found = estate.assess_folder(CORPUS / "objects", guide_version)
    n = {"correct": 0, "too_permissive": 0, "too_cautious": 0, "manual": 0}
    hits = total = 0
    rows = []
    for key, e in exp.items():
        rec, want = found[key]["recommended"]["outcome"], e["outcome"]
        if rec == want:
            o = "correct"
        elif rec == policy.UNKNOWN:
            o = "manual"
        elif policy.rank(rec) < policy.rank(want):
            o = "too_permissive"
        else:
            o = "too_cautious"
        n[o] += 1
        got = {f["type"] for f in found[key]["findings"]}
        want_f = {f for f in e["findings"] if f in KEY}
        total += len(want_f)
        hits += len(want_f & got)
        rows.append({"key": key, "expected": want, "recommended": rec, "outcome": o})
    return {"guide": guide_version, "outputs": len(exp), **n, "findings_recall": f"{hits}/{total}", "rows": rows}


if __name__ == "__main__":
    s = run()
    print(f"Rules {s['guide']}: {s['outputs']} outputs; correct {s['correct']}, too permissive {s['too_permissive']}, "
          f"too cautious {s['too_cautious']}, manual {s['manual']}; key findings {s['findings_recall']}")
