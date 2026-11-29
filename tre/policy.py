"""The outcomes, the output-checking rules (by version), the projects and the people, from policies/.

All fictional. Outcomes: SAFE (safe to release), CHANGES (release after changes), WITHHOLD. Two states sit
outside them: UNASSESSED (nobody has checked it) and UNKNOWN (the rules can't judge it: a manual check).
Both keep an output in the airlock.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

POLICIES = Path(os.environ.get("TRE_POLICIES") or Path(__file__).resolve().parents[1] / "policies")
UNASSESSED, UNKNOWN = "UNASSESSED", "UNKNOWN"


@lru_cache
def vocabulary() -> dict:
    return json.loads((POLICIES / "vocabulary.json").read_text())


def outcomes() -> dict[str, dict]:
    return {o["code"]: o for o in vocabulary()["outcomes"]}


def rank(code: str) -> int:
    """Higher is more cautious. UNASSESSED and UNKNOWN rank above everything: until a person decides, the output
    stays in the airlock."""
    if code in (UNASSESSED, UNKNOWN):
        return 99
    return outcomes()[code]["rank"]


def name(code: str) -> str:
    return outcomes()[code]["name"] if code in outcomes() else {"UNKNOWN": "Manual check", "UNASSESSED": "Not checked"}.get(code, code)


def highest(codes) -> str | None:
    codes = [c for c in codes if c]
    return max(codes, key=rank) if codes else None


def projects() -> dict[str, dict]:
    return {p["code"]: p for p in vocabulary()["projects"]}


def guide_versions() -> list[str]:
    return sorted((p.stem.split("-", 1)[1] for p in POLICIES.glob("guide-*.json")),
                  key=lambda v: tuple(int(x) for x in v.split(".")))


@lru_cache
def guide(version: str | None = None) -> dict:
    v = version or guide_versions()[-1]
    if v not in guide_versions():
        raise KeyError(f"no rules version {v} (have {', '.join(guide_versions())})")
    g = json.loads((POLICIES / f"guide-{v}.json").read_text())
    g["by_id"] = {r["id"]: r for r in g["rules"]}
    g["ref"] = f"{g['guide_id']} {g['version']}"
    return g


@lru_cache
def people() -> dict[str, dict]:
    return {p["id"]: p for p in json.loads((POLICIES / "people.json").read_text())["people"]}
