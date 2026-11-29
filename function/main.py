"""The DataEngine function: an object was written to the airlock view (S3 or NFSv4), so assess it.

The element trigger publishes each ObjectCreated event to the Event Broker; DataEngine runs this handler.
It assesses the object against the current guide, with the model if an approved endpoint is configured, and
records the result in VAST DataBase. It never labels: only a person's decision, through the portal, does.
"""
from __future__ import annotations

import os

from vast.dataengine.sdk import Context, VastEvent

from tre import service
from deploy.vaststore import VastStore

_store = {}


def init(ctx: Context) -> None:
    s3 = ctx.secrets.get("tre-s3") or {}
    model = ctx.secrets.get("tre-model") or {}
    if model.get("api-key"):
        os.environ["TRE_MODEL_KEY"] = model["api-key"].strip()
    _store["s"] = VastStore(os.environ["TRE_S3_ENDPOINT"], os.environ["TRE_BUCKET"], os.environ["TRE_DB_BUCKET"],
                            s3["access-key"].strip(), s3["secret-key"].strip())
    ctx.logger.info(f"tre ready: objects {os.environ['TRE_BUCKET']}, records {os.environ['TRE_DB_BUCKET']}")


def handler(ctx: Context, event: VastEvent) -> dict:
    if not _store:
        init(ctx)
    e = event.as_element_event()
    if e.bucket != os.environ["TRE_BUCKET"]:
        return {"skipped": f"{e.bucket}: not the airlock view"}
    rec = service.on_object(_store["s"], e.object_key, via="event")
    if not rec:
        return {"skipped": e.object_key}
    a = rec["assessment"]
    return {"key": e.object_key, "status": rec["status"], "recommended": a["recommended"]["outcome"],
            "findings": [f["type"] for f in a["findings"]], "method": a["method"]}
