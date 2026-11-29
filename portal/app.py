"""The output-checking console: the airlock queue, an output's evidence and decision, releases, the rules.

Who you are comes from the demo's sign-in (a header naming one of the fictional people); a real TRE uses its
own identity provider. Every route checks what that person may see; a request they may not see is answered
as not found.

    TRE_STORE=local uvicorn portal.app:app --port 8097
"""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

from tre import access, labels, policy, review, service
from tre.store import LocalStore

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "data" / "synthetic" / "objects"
app = FastAPI(title="TRE assurance", docs_url=None, redoc_url=None)


def make_store():
    if os.environ.get("TRE_STORE", "local") == "vast":
        from deploy.vaststore import VastStore
        return VastStore.from_env()
    s = LocalStore()
    if not s.keys():
        s.reset(SEED)
    return s


store = make_store()


def person(x_demo_person: str | None) -> dict:
    p = policy.people().get(x_demo_person or "")
    if not p:
        raise HTTPException(401, "sign in as one of the demo people")
    return p


def visible_rec(p: dict, key: str) -> dict:
    rec = store.get(key)
    if not rec or not service.may_see(p, rec):
        raise HTTPException(404, "no such output")
    return rec


def summary(rec: dict) -> dict:
    a = rec.get("assessment") or {}
    rec_ = (a.get("recommended") or {}).get("outcome")
    return {"key": rec["key"], "status": rec.get("status"), "format": (a.get("object") or {}).get("format"),
            "project": rec.get("project") or a.get("project"), "request": a.get("request"), "requested_by": a.get("requested_by"),
            "recommended": rec_, "recommended_name": policy.name(rec_) if rec_ else None,
            "declared": a.get("observed_outcome"), "severity": a.get("severity", 0),
            "findings": [f["type"] for f in a.get("findings", [])], "released": bool(rec.get("label")),
            "pending_by": (rec.get("pending") or {}).get("name")}


@app.get("/", response_class=HTMLResponse)
def index():
    return (ROOT / "portal" / "static" / "index.html").read_text()


@app.get("/api/info")
def info():
    g = policy.guide(service.current_guide(store))
    return {"mode": store.mode, "guide": g["ref"], "guide_version": g["version"], "guide_versions": policy.guide_versions(),
            "policy": policy.vocabulary()["policy_name"], "projects": policy.vocabulary()["projects"],
            "public_key": labels.public_key_b64()}


@app.get("/api/people")
def people():
    return [{"id": p["id"], "name": p["name"], "org": p["org"], "roles": p["roles"], "projects": p["projects"]}
            for p in policy.people().values()]


@app.get("/api/overview")
def overview(x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    recs = service.visible(store, p["id"])
    checker = bool(set(p["roles"]) & {"output_checker", "custodian"})
    unassessed, source = service.backlog(store) if checker else ([], None)
    return {"visible": len(recs), "unassessed": len(unassessed), "backlog_source": source,
            "total": len(store.keys()) if checker else None, "status": Counter(r.get("status") for r in recs),
            "findings": Counter(f for r in recs for f in {x["type"] for x in (r.get("assessment") or {}).get("findings", [])}),
            "recommended": Counter((r.get("assessment") or {}).get("recommended", {}).get("outcome") for r in recs if r.get("assessment"))}


@app.get("/api/queue")
def queue(view: str = "airlock", x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    rows = [summary(r) for r in service.visible(store, p["id"]) if r.get("assessment")]
    want = {"airlock": ("in-airlock", "second-check"), "released": ("released",), "withheld": ("withheld",)}.get(view)
    if want:
        rows = [r for r in rows if r["status"] in want]
    return sorted(rows, key=lambda r: (r["status"] != "second-check", -r["severity"], r["key"]))


@app.get("/api/object")
def get_object(key: str, x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    rec = visible_rec(p, key)
    a = rec["assessment"]
    g = policy.guide(a["guide_version"])
    try:
        review.check(p["id"], a, "release", reason="(probe)", authority_ref="(probe)", current_guide=service.current_guide(store),
                     pending=rec.get("pending"))
        may = "release" if a["recommended"]["outcome"] == "SAFE" else ("confirm" if rec.get("pending") else "exception")
    except review.Refused as e:
        may = f"refused: {e}"
    return {**summary(rec), "assessment": a, "decision": rec.get("decision"), "pending": rec.get("pending"),
            "label": rec.get("label"), "binding": rec.get("binding"), "tags": rec.get("tags") or {},
            "verified": service.verify(store, key) if rec.get("binding") else None, "audit": rec.get("audit", []),
            "rules": {r: {k: v for k, v in g["by_id"][r].items()} for r in a["recommended"]["rules"] if r in g["by_id"]},
            "you": {"may": may, "name": p["name"], "roles": p["roles"]}}


class Decision(BaseModel):
    key: str
    action: str
    reason: str = ""
    authority_ref: str = ""


@app.post("/api/decide")
def decide(d: Decision, x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    visible_rec(p, d.key)
    try:
        rec = service.decide(store, d.key, p["id"], d.action, d.reason, d.authority_ref)
    except review.Refused as e:
        raise HTTPException(403, str(e))
    return summary(rec)


@app.get("/api/content")
def content(key: str, x_demo_person: str | None = Header(None)):
    """Take the output out, as this person. On VAST the read uses their own S3 key, so VAST's identity policy,
    matched against the output's tags, allows or refuses it. Locally the same rule is simulated."""
    p = person(x_demo_person)
    rec = visible_rec(p, key)
    if store.mode == "local":
        if not access.tags_allow(p, rec.get("tags") or {}):
            raise HTTPException(403, "refused (simulated in local mode): " + ("it hasn't been released" if not rec.get("tags")
                                                                              else "not released to your project"))
        return FileResponse(store.path(key), filename=Path(key).name, headers={"X-Enforced-By": "local simulation"})
    try:
        data = store.read_as(p["id"], key)
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
        raise HTTPException(403, f"VAST refused the read ({code})" + ("" if rec.get("tags") else ": it hasn't been released"))
    return Response(data, media_type="application/octet-stream", headers={"X-Enforced-By": "VAST"})


@app.post("/api/upload")
async def upload(key: str = Form(...), file: UploadFile = File(...), x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    key = key.strip("/")
    if not key or ".." in key:
        raise HTTPException(400, "choose a project and request")
    store.put(key, await file.read())
    rec = service.on_object(store, key, via="upload") if store.mode == "local" else None
    return {"key": key, "by": p["name"], "status": (rec or {}).get("status", "queued")}


@app.post("/api/sweep")
def sweep(x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    if not set(p["roles"]) & {"output_checker", "custodian"}:
        raise HTTPException(403, "the airlock sweep is for output checkers")
    return {"checked": service.sweep(store)}


class Guide(BaseModel):
    version: str


@app.post("/api/guide")
def set_guide(g: Guide, x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    try:
        back = service.set_guide(store, g.version, p["id"])
    except review.Refused as e:
        raise HTTPException(403, str(e))
    return {"guide": g.version, "back": back}


@app.get("/api/guide")
def get_guide(version: str | None = None):
    g = policy.guide(version or service.current_guide(store))
    return {k: g[k] for k in ("ref", "title", "issued", "authority", "illustrative", "default")} | {
        "changes": g.get("changes", []), "rules": g["rules"]}


@app.post("/api/demo/reset")
def reset(x_demo_person: str | None = Header(None)):
    p = person(x_demo_person)
    if "custodian" not in p["roles"] and "output_checker" not in p["roles"] or os.environ.get("TRE_DEMO_RESET", "1") != "1":
        raise HTTPException(403, "not allowed")
    store.reset(SEED)
    return {"objects": len(store.keys())}


@app.post("/api/demo/edit")
def edit(key: str = Form(...), x_demo_person: str | None = Header(None)):
    """Simulate a released output being changed afterwards: append a row, as a new write would."""
    p = person(x_demo_person)
    visible_rec(p, key)
    data = store.path(key).read_bytes() if store.mode == "local" else store.read(key)
    new = data + b"90+,4\n"
    store.put(key, new)
    if store.mode == "local":
        rec = service.on_object(store, key, via="write")
    else:
        import hashlib
        import time
        want, rec, t0 = hashlib.sha256(new).hexdigest(), None, time.time()
        while time.time() - t0 < 90:
            rec = store.get(key)
            if rec and rec.get("sha256") == want:
                break
            time.sleep(1)
    return {"key": key, "status": (rec or {}).get("status", "queued")}
