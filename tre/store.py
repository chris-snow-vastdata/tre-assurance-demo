"""Where objects and records live. LocalStore: a folder standing in for the object view, and JSON records.
VastStore (deploy) keeps the same interface over S3 and VAST DataBase.

A record is everything known about one object: its latest assessment, the decision and label if any, the
binding, the tags set, and an append-only audit trail.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LocalStore:
    mode = "local"

    def __init__(self, root: Path | None = None):
        self.root = Path(root or os.environ.get("TRE_LOCAL_ROOT") or ROOT / "data" / "buckets")
        self.objects = self.root / "objects"
        self.records = self.root / "records"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.records.mkdir(parents=True, exist_ok=True)
        self.state = self.root / "state.json"
        self._lock = threading.Lock()

    # objects
    def keys(self) -> list[str]:
        return sorted(str(p.relative_to(self.objects)) for p in self.objects.rglob("*") if p.is_file())

    def path(self, key: str) -> Path:
        p = (self.objects / key).resolve()
        if self.objects.resolve() not in p.parents:
            raise ValueError("key outside the store")
        return p

    def put(self, key: str, data: bytes) -> None:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def set_tags(self, key: str, tags: dict) -> None:
        """S3 object tags on VAST; kept in the record here."""
        rec = self.get(key) or {"key": key}
        rec["tags"] = tags
        self.save(rec)

    # records
    def _rpath(self, key: str) -> Path:
        return self.records / (key.replace("/", "__") + ".json")

    def get(self, key: str) -> dict | None:
        p = self._rpath(key)
        return json.loads(p.read_text()) if p.exists() else None

    def save(self, rec: dict) -> None:
        with self._lock:   # write then rename, so a reader never sees half a file (the sweep runs in parallel)
            dest = self._rpath(rec["key"])
            tmp = dest.with_suffix(f".{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(rec, indent=1, default=str))
            os.replace(tmp, dest)

    def all(self) -> list[dict]:
        return [json.loads(p.read_text()) for p in sorted(self.records.glob("*.json"))]

    # settings (the current guide version)
    def setting(self, name: str, default=None):
        s = json.loads(self.state.read_text()) if self.state.exists() else {}
        return s.get(name, default)

    def set_setting(self, name: str, value) -> None:
        with self._lock:
            s = json.loads(self.state.read_text()) if self.state.exists() else {}
            s[name] = value
            self.state.write_text(json.dumps(s, indent=1))

    def reset(self, seed: Path | None = None) -> None:
        """Back to the start: the seed objects, no records."""
        shutil.rmtree(self.root, ignore_errors=True)
        self.__init__(self.root)
        if seed:
            shutil.copytree(seed, self.objects, dirs_exist_ok=True)
