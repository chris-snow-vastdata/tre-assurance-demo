"""The service: an output arrives in the airlock, an output checker decides, the rules change.

The same code runs in the DataEngine function (on each event) and in the portal. Every step appends to the
output's audit trail, refusals included. Status: in-airlock (checked, awaiting a decision), second-check (one
output checker released an exception; a second must confirm), released, withheld.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import access, assess as assess_mod, estate, extract, labels, model, policy, review

INTERNAL = ("_releases/",)


def audit(rec: dict, event: str, who: str = "service", **detail) -> None:
    rec.setdefault("audit", []).append({"at": assess_mod.now(), "event": event, "by": who, **detail})


def current_guide(store) -> str:
    return store.setting("guide_version") or policy.guide_versions()[0]


def _path(store, key):
    return store.path(key) if hasattr(store, "path") else store.fetch(key)


def link_all(store) -> None:
    """Differencing and duplicates need every output: re-link after each check."""
    recs = {r["key"]: r for r in store.all() if r.get("assessment")}
    assessments = {k: r["assessment"] for k, r in recs.items()}
    for k in estate.link(assessments, lambda key: _path(store, key), current_guide(store)):
        store.save(recs[k] | {"assessment": assessments[k]})


def on_object(store, key: str, via: str = "event", link: bool = True) -> dict | None:
    if key.startswith(INTERNAL) or key.endswith("/"):
        return None
    path = _path(store, key)
    sha = extract.sha256(path)
    rec = store.get(key) or {"key": key, "status": "unassessed"}
    g = current_guide(store)
    if rec.get("assessment") and rec["assessment"]["object"]["sha256"] == sha and rec["assessment"]["guide_version"] == g:
        audit(rec, "event-repeated", via=via)
        store.save(rec)
        return rec
    if rec.get("label") and rec.get("binding", {}).get("object", {}).get("sha256") != sha:
        audit(rec, "release-invalidated", reason="the output changed after it was released")
        rec.setdefault("history", []).append({"label": rec["label"], "binding": rec.get("binding"), "decision": rec.get("decision")})
        rec.update(label=None, binding=None, decision=None, pending=None, status="in-airlock")
        if hasattr(store, "set_tags"):
            store.set_tags(key, {})
        rec["tags"] = {}
    a = model.assess(path, key, g) if model.configured() else assess_mod.assess(path, key, g)
    rec.update(assessment=a, sha256=sha, project=a.get("project"))
    if rec.get("status") == "released" and rec.get("label") and a["recommended"]["outcome"] != "SAFE" \
            and not rec["label"].get("exception"):
        rec["status"] = "in-airlock"
        audit(rec, "release-questioned", reason=f"{a['guide']} recommends {policy.name(a['recommended']['outcome']).lower()}")
    elif rec.get("status") not in ("released",):
        rec["status"] = "in-airlock"
    audit(rec, "checked", via=via, assessment=a["id"], guide=a["guide"], recommended=policy.name(a["recommended"]["outcome"]),
          findings=[f["type"] for f in a["findings"]])
    store.save(rec)
    if link:
        link_all(store)
    return store.get(key)


def decide(store, key: str, person_id: str, action: str, reason: str = "", authority_ref: str = "") -> dict:
    rec = store.get(key)
    if not rec or not rec.get("assessment"):
        raise review.Refused("not checked yet")
    try:
        d = review.check(person_id, rec["assessment"], action, reason, authority_ref,
                         current_sha256=extract.sha256(_path(store, key)), current_guide=current_guide(store),
                         pending=rec.get("pending"))
    except review.Refused as e:
        audit(rec, "decision-refused", who=person_id, action=action, reason=str(e))
        store.save(rec)
        raise
    if action == "withhold":
        rec.update(status="withheld", decision=d, pending=None)
        audit(rec, "withheld", who=person_id, decision=d["id"], reason=d["reason"])
    elif not d["final"]:
        rec.update(status="second-check", pending=d)
        audit(rec, "first-check", who=person_id, decision=d["id"], reason=d["reason"])
    else:
        first = rec.get("pending")
        label = labels.make_label(d, rec["assessment"], first if d.get("second_check_of") else None)
        binding = labels.bind(label, d)
        t = access.tags(label)
        if hasattr(store, "set_tags"):
            store.set_tags(key, t)
        rec.update(status="released", decision=d, pending=None, label=label, binding=binding, tags=t)
        audit(rec, "released", who=person_id, decision=d["id"], exception=d.get("exception", False),
              second_check_of=d.get("second_check_of"), reason=d.get("reason") or None)
    store.save(rec)
    return rec


def verify(store, key: str):
    rec = store.get(key)
    if not rec or not rec.get("binding"):
        return False, ["this output has not been released"]
    return labels.verify(rec["binding"], rec["label"], key, extract.sha256(_path(store, key)))


def backlog(store):
    source = "the object store"
    try:
        keys, source = store.catalog_keys() if hasattr(store, "catalog_keys") else (store.keys(), "the local folder")
        if hasattr(store, "catalog_keys"):
            live = set(store.keys())
            keys = [k for k in keys if k in live]
    except Exception:  # noqa: BLE001
        keys = store.keys()
    known = {r["key"] for r in store.all() if r.get("assessment")}
    return [k for k in keys if k not in known and not k.startswith(INTERNAL)], source


def sweep(store) -> list[str]:
    todo, _source = backlog(store)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda k: on_object(store, k, via="sweep", link=False), todo))
    link_all(store)
    return todo


def set_guide(store, version: str, person_id: str) -> list[dict]:
    p = policy.people().get(person_id)
    if not p or "custodian" not in p["roles"]:
        raise review.Refused("only the data custodian issues a new version of the rules")
    policy.guide(version)
    store.set_setting("guide_version", version)

    before = {r["key"]: r for r in store.all() if r.get("assessment")}
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda r: on_object(store, r["key"], via=f"rules {version}", link=False), before.values()))
    link_all(store)
    back = []
    for k, old in before.items():
        new = store.get(k)
        was, now_ = old["assessment"]["recommended"]["outcome"], new["assessment"]["recommended"]["outcome"]
        if was != now_:
            why = estate.needs_reassessment(old, old["assessment"]["object"]["sha256"], version) or f"rules {version}"
            back.append({"key": k, "why": why, "status": new["status"], "now": policy.name(now_)})
    return sorted(back, key=lambda b: b["key"])


def may_see(person: dict, rec: dict) -> bool:
    return access.can_see(person, rec.get("project") or (rec.get("assessment") or {}).get("project"))


def visible(store, person_id: str) -> list[dict]:
    p = policy.people()[person_id]
    return [r for r in store.all() if may_see(p, r)]
