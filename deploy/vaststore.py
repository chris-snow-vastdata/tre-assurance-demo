"""The store on VAST: objects and their tags over S3, records and settings in VAST DataBase, the backlog from
VAST Catalog, and reads made with each person's own S3 key, so VAST, not this code, decides.

Records are append-only: every save is a new row (key, version), and the latest version is the record.
Older rows are the history VAST DataBase keeps.

Environment (set by deploy/de.py): TRE_S3_ENDPOINT, TRE_BUCKET (objects), TRE_DB_BUCKET,
TRE_S3_ACCESS_KEY / _SECRET_KEY (the service identity), TRE_PEOPLE_KEYS (JSON: person -> keys),
VMS_URL, VMS_TENANT, VMS_USER, VMS_PASSWORD (the tenant admin, for VAST Catalog).
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

import boto3
import pyarrow as pa
import vastdb
from ibis import _

SCHEMA = "airlock"
TABLES = {
    "records": pa.schema([("key", pa.string()), ("version", pa.int64()), ("saved_at", pa.string()), ("status", pa.string()),
                          ("sha256", pa.string()), ("record", pa.string())]),
    "settings": pa.schema([("name", pa.string()), ("version", pa.int64()), ("value", pa.string())]),
}


class VastStore:
    mode = "vast"

    def __init__(self, endpoint, bucket, db_bucket, access, secret, people_keys=None):
        self.endpoint, self.bucket, self.db_bucket = endpoint, bucket, db_bucket
        self.s3 = boto3.client("s3", endpoint_url=endpoint, aws_access_key_id=access, aws_secret_access_key=secret,
                               region_name="us-east-1")
        self.db = vastdb.connect(endpoint=endpoint, access=access, secret=secret)
        self.people_keys = people_keys or {}
        self._lock = threading.Lock()
        self._tmp = Path(tempfile.mkdtemp(prefix="tre-"))
        self._all = {"at": 0.0, "rows": None}       # all(), for a moment: every page render reads it several times
        self._catalog = {"at": 0.0, "keys": None}   # VAST Catalog is a 30-minute snapshot: no need to ask each time
        with self.db.transaction() as tx:
            b = tx.bucket(db_bucket)
            s = b.schema(SCHEMA, fail_if_missing=False) or b.create_schema(SCHEMA)
            for name, cols in TABLES.items():
                if not s.table(name, fail_if_missing=False):
                    s.create_table(name, cols)

    @classmethod
    def from_env(cls):
        e = os.environ
        return cls(e["TRE_S3_ENDPOINT"], e["TRE_BUCKET"], e["TRE_DB_BUCKET"], e["TRE_S3_ACCESS_KEY"],
                   e["TRE_S3_SECRET_KEY"], json.loads(e.get("TRE_PEOPLE_KEYS") or "{}"))

    # objects ---------------------------------------------------------------------------------------------
    def keys(self) -> list[str]:
        out = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket):
            out += [o["Key"] for o in page.get("Contents", []) if not o["Key"].endswith("/")]
        return sorted(out)

    def fetch(self, key: str) -> Path:
        """A private local copy to read (bounded by extract's limits), named so the format sniffing still works."""
        p = self._tmp / key
        p.parent.mkdir(parents=True, exist_ok=True)
        self.s3.download_file(self.bucket, key, str(p))
        return p

    def read(self, key: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def put(self, key: str, data: bytes) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data)

    def set_tags(self, key: str, tags: dict) -> None:
        self.s3.put_object_tagging(Bucket=self.bucket, Key=key,
                                   Tagging={"TagSet": [{"Key": k, "Value": v} for k, v in tags.items()]})

    def tags(self, key: str) -> dict:
        return {t["Key"]: t["Value"] for t in self.s3.get_object_tagging(Bucket=self.bucket, Key=key)["TagSet"]}

    def read_as(self, person_id: str, key: str) -> bytes:
        """Read with the person's own S3 key: VAST applies their identity policy (clearance and nationality
        against the object's tags) and refuses what the label doesn't allow."""
        k = self.people_keys.get(person_id)
        if not k:
            raise PermissionError(f"no VAST identity for {person_id}")
        s3 = boto3.client("s3", endpoint_url=self.endpoint, aws_access_key_id=k["access"],
                          aws_secret_access_key=k["secret"], region_name="us-east-1")
        return s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    # records ---------------------------------------------------------------------------------------------
    def _rows(self, table, pred=None) -> list[dict]:
        with self.db.transaction() as tx:
            t = tx.bucket(self.db_bucket).schema(SCHEMA).table(table)
            return t.select(predicate=pred).read_all().to_pylist() if pred is not None else t.select().read_all().to_pylist()

    def _insert(self, table, row) -> None:
        with self.db.transaction() as tx:
            t = tx.bucket(self.db_bucket).schema(SCHEMA).table(table)
            t.insert(pa.RecordBatch.from_pylist([row], schema=TABLES[table]))

    def get(self, key: str) -> dict | None:
        rows = self._rows("records", _.key == key)
        return json.loads(max(rows, key=lambda r: r["version"])["record"]) if rows else None

    def save(self, rec: dict) -> None:
        with self._lock:
            rows = self._rows("records", _.key == rec["key"])
            v = max((r["version"] for r in rows), default=0) + 1
            from tre.assess import now
            self._insert("records", {"key": rec["key"], "version": v, "saved_at": now(), "status": rec.get("status") or "",
                                     "sha256": rec.get("sha256") or "", "record": json.dumps(rec, default=str)})
            self._all["at"] = 0.0

    def all(self) -> list[dict]:
        import time
        if self._all["rows"] is not None and time.time() - self._all["at"] < 2.0:
            return json.loads(json.dumps(self._all["rows"]))
        latest = {}
        for r in self._rows("records"):
            if r["key"] not in latest or r["version"] > latest[r["key"]]["version"]:
                latest[r["key"]] = r
        rows = [json.loads(r["record"]) for _k, r in sorted(latest.items())]
        self._all.update(rows=rows, at=time.time())
        return json.loads(json.dumps(rows))

    def setting(self, name: str, default=None):
        rows = self._rows("settings", _.name == name)
        return json.loads(max(rows, key=lambda r: r["version"])["value"]) if rows else default

    def set_setting(self, name: str, value) -> None:
        rows = self._rows("settings", _.name == name)
        self._insert("settings", {"name": name, "version": max((r["version"] for r in rows), default=0) + 1,
                                  "value": json.dumps(value)})

    def reset(self, seed: Path) -> None:
        """Back to the start of the demo: the seed files as they were, no records, no tags, no settings.
        Restoring a changed file fires its trigger, so wait for those assessments, then clear everything."""
        import hashlib
        import time
        seed_keys = {str(p.relative_to(seed)): p for p in seed.rglob("*") if p.is_file()}
        restored = []
        for key, p in seed_keys.items():
            try:
                same = self.s3.head_object(Bucket=self.bucket, Key=key)["ETag"].strip('"') == hashlib.md5(p.read_bytes()).hexdigest()
            except Exception:  # noqa: BLE001
                same = False
            if not same:
                self.put(key, p.read_bytes())
                restored.append(key)
        for key in self.keys():
            if key not in seed_keys:
                self.s3.delete_object(Bucket=self.bucket, Key=key)
        t0 = time.time()
        while restored and time.time() - t0 < 180:
            if all((self.get(k) or {}).get("sha256") == hashlib.sha256(seed_keys[k].read_bytes()).hexdigest() for k in restored):
                break
            time.sleep(3)
        time.sleep(3)
        with self.db.transaction() as tx:
            s = tx.bucket(self.db_bucket).schema(SCHEMA)
            for name, cols in TABLES.items():
                t = s.table(name, fail_if_missing=False)
                if t:
                    t.drop()
                s.create_table(name, cols)
        for key in seed_keys:
            self.s3.delete_object_tagging(Bucket=self.bucket, Key=key)
        self._all["at"] = 0.0

    # the backlog -------------------------------------------------------------------------------------------
    def catalog_keys(self) -> tuple[list[str], str]:
        """Every file in the objects view, from VAST Catalog (a periodic snapshot of the namespace), queried
        through VMS as the tenant admin so the answer is scoped to the tenant."""
        import time
        if self._catalog["keys"] is not None and time.time() - self._catalog["at"] < 120:
            return list(self._catalog["keys"]), "VAST Catalog"
        import requests
        import urllib3
        urllib3.disable_warnings()
        vms, tenant = os.environ["VMS_URL"].rstrip("/"), os.environ.get("VMS_TENANT", "")
        tok = requests.post(f"{vms}/api/token/{tenant}", data={"username": os.environ["VMS_USER"],
                                                              "password": os.environ["VMS_PASSWORD"]},
                            verify=False, timeout=30).json()["access"]
        url, params, out = f"{vms}/api/bigcatalogconfig/query_data/", {
            "path": "/", "fields": "parent_path,name,element_type", "filters": "{}", "limit": 5000}, []
        while url:
            r = requests.get(url, headers={"Authorization": "Bearer " + tok}, params=params, verify=False, timeout=120)
            r.raise_for_status()
            d = r.json()
            out += [dict(zip(d["prop_list"], row)) for row in d["results"]]
            url, params = d.get("next"), None
        root = f"/{self.bucket}/"
        keys = sorted({(e["parent_path"].rstrip("/") + "/" + e["name"])[len(root):] for e in out
                       if str(e.get("element_type", "FILE")).upper() == "FILE" and (e["parent_path"].rstrip("/") + "/").startswith(root)})
        self._catalog.update(keys=keys, at=time.time())
        return keys, "VAST Catalog"
