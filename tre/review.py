"""Decisions on an output: who may release or withhold it, bound to the exact bytes, rules version and check.

  - researchers decide nothing about outputs, their own included;
  - an output checker may release an output the rules found safe, or withhold any output with a reason;
  - releasing an output the rules flagged (an exception) needs a reason and a second, different output checker
    to confirm it: the two-person rule. The data custodian may release an exception alone, with an authority
    reference;
  - a decision on a stale check (the output or the rules have changed since) is refused.
Every attempt, allowed or refused, goes to the audit trail.
"""
from __future__ import annotations

import hashlib

from . import assess as assess_mod, policy

ACTIONS = ("release", "withhold")


class Refused(Exception):
    pass


def check(person_id: str, a: dict, action: str, reason: str = "", authority_ref: str = "", current_sha256=None,
          current_guide=None, pending: dict | None = None) -> dict:
    """The decision, if allowed. pending is an earlier first approval awaiting its second check."""
    p = policy.people().get(person_id)
    if not p:
        raise Refused("unknown person")
    if action not in ACTIONS:
        raise Refused(f"unknown action {action}")
    roles = set(p["roles"])
    if not roles & {"output_checker", "custodian"}:
        raise Refused(f"{p['name']} is a researcher: researchers don't decide on outputs, their own included")
    if current_sha256 and current_sha256 != a["object"]["sha256"]:
        raise Refused("stale: the output has changed since it was checked; check it again first")
    if current_guide and current_guide != a["guide_version"]:
        raise Refused(f"stale: the rules are now {current_guide}; this check used {a['guide_version']}")
    d = {"person": person_id, "name": p["name"], "action": action, "assessment_id": a["id"],
         "object": {"key": a["object"]["key"], "sha256": a["object"]["sha256"]}, "guide": a["guide"],
         "project": a.get("project"), "reason": reason.strip(), "authority_ref": authority_ref.strip(), "at": assess_mod.now(),
         "role": "custodian" if "custodian" in roles else "output_checker"}
    if action == "withhold":
        if not d["reason"]:
            raise Refused("withholding needs a reason: it is the feedback the researcher gets")
        return d | {"id": _id(d), "final": True}
    rec = a["recommended"]["outcome"]
    if rec == "SAFE":
        return d | {"id": _id(d), "final": True, "exception": False}
    # an exception: the rules flagged it, or couldn't read it
    if not d["reason"]:
        raise Refused(f"the rules recommend {policy.name(rec).lower()}: releasing it anyway needs a reason")
    if "custodian" in roles:
        if not d["authority_ref"]:
            raise Refused("the custodian releasing an exception alone needs an authority reference")
        return d | {"id": _id(d), "final": True, "exception": True}
    if pending and pending.get("assessment_id") == a["id"]:
        if pending["person"] == person_id:
            raise Refused("the second check must be a different output checker")
        return d | {"id": _id(d), "final": True, "exception": True, "second_check_of": pending["id"]}
    return d | {"id": _id(d), "final": False, "exception": True}


def _id(d: dict) -> str:
    return hashlib.sha256(f"{d['assessment_id']}|{d['person']}|{d['action']}|{d['at']}".encode()).hexdigest()[:16]
