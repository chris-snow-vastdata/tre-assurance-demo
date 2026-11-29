"""Releases and bindings: what an approved output emits, and how anyone checks it later.

A release record says what was released, from which project, under which rules, and who decided it (both
output checkers for an exception). The binding ties it to the output's exact bytes (sha256) and the decision,
signed with Ed25519: verify() fails if the output changed, the record was edited, the binding names another
file, or the signature doesn't hold. The format is this demo's own and illustrative.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import policy

KEYS = Path(os.environ.get("TRE_KEYS") or Path(__file__).resolve().parents[1] / "keys")
ILLUSTRATIVE_LABEL = "Illustrative demo release record, in this demo's own format."
ILLUSTRATIVE_BINDING = "Illustrative demo binding of the release to the output's bytes."


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def signing_key() -> Ed25519PrivateKey:
    """The demo's signing key: TRE_SIGNING_KEY (PEM) if set, else keys/signing.pem, made on first use."""
    pem = os.environ.get("TRE_SIGNING_KEY")
    if pem:
        return serialization.load_pem_private_key(pem.encode(), None)
    f = KEYS / "signing.pem"
    if not f.exists():
        KEYS.mkdir(parents=True, exist_ok=True)
        k = Ed25519PrivateKey.generate()
        f.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
        f.chmod(0o600)
    return serialization.load_pem_private_key(f.read_bytes(), None)


def public_key_b64(key: Ed25519PrivateKey | None = None) -> str:
    pub = (key or signing_key()).public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(pub).decode()


def make_label(decision: dict, a: dict, first: dict | None = None) -> dict:
    v = policy.vocabulary()
    by = [first["name"], decision["name"]] if first else [decision["name"]]
    return {"illustrative": ILLUSTRATIVE_LABEL, "policy": v["policy_id"], "release": "approved",
            "marking": "RELEASED" + (" (EXCEPTION)" if decision.get("exception") else ""),
            "project": a.get("project"), "request": a.get("request"), "requested_by": a.get("requested_by"),
            "recommended": a["recommended"]["outcome"], "exception": bool(decision.get("exception")),
            "reason": decision.get("reason") or None, "created": decision["at"], "decided_by": " and ".join(by),
            "decision_id": decision["id"], "guide": decision["guide"]}


def bind(label: dict, decision: dict, key: Ed25519PrivateKey | None = None) -> dict:
    key = key or signing_key()
    body = {"object": decision["object"], "label_sha256": hashlib.sha256(canonical(label)).hexdigest(),
            "decision_id": decision["id"], "assessment_id": decision["assessment_id"], "guide": decision["guide"]}
    return {"illustrative": ILLUSTRATIVE_BINDING, **body, "alg": "Ed25519", "public_key": public_key_b64(key),
            "signature": base64.b64encode(key.sign(canonical(body))).decode()}


def verify(binding: dict, label: dict, object_key: str, object_sha256: str,
           trusted_public_key: str | None = None) -> tuple[bool, list[str]]:
    """(True, []) or (False, reasons). trusted_public_key defaults to this deployment's own key: a binding
    that carries some other key is not trusted just because its signature matches that key."""
    errs = []
    if binding.get("object", {}).get("key") != object_key:
        errs.append(f"wrong object: the binding is for {binding.get('object', {}).get('key')}")
    if binding.get("object", {}).get("sha256") != object_sha256:
        errs.append("the object has changed since it was labelled")
    if binding.get("label_sha256") != hashlib.sha256(canonical(label)).hexdigest():
        errs.append("the label has been altered")
    trusted = trusted_public_key or public_key_b64()
    if binding.get("public_key") != trusted:
        errs.append("signed with an untrusted key")
    body = {k: binding.get(k) for k in ("object", "label_sha256", "decision_id", "assessment_id", "guide")}
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(trusted)).verify(base64.b64decode(binding.get("signature", "")),
                                                                            canonical(body))
    except Exception:  # noqa: BLE001
        errs.append("the signature does not verify")
    return (not errs, errs)
