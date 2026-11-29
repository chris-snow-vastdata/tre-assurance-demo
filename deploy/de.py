#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["requests", "pyyaml", "cryptography", "boto3"]
# ///
"""Deploy TRE assurance (output checking) on a VAST cluster, in its own tenant.

    uv run deploy/de.py up [LAST [FIRST]]   create everything, in order, checking each object first
    uv run deploy/de.py status              show what exists
    uv run deploy/de.py down                delete what up created

    output written to s3://<prefix>airlock/...  (S3 or NFSv4)
      -> element trigger -> VAST Event Broker (view <prefix>kafka) -> DataEngine function tre-assess
      -> assessment recorded in VAST DataBase (<prefix>records/airlock/records)
    a person decides in the review console -> label + signed binding, object tags set
      -> each person's VAST identity policy allows reads only for tags within their clearance and nation

Settings come from deploy/tre.env (see deploy/tre.env.example), or the file TRE_ENV_FILE
names; a variable in the environment overrides the file. With a cluster admin login (VMS_ADMIN_PASSWORD) it
creates the tenant, its VIP pool and its admin; without one it works inside a tenant the platform team made.
Keys and passwords made on the way are kept in the state file (git-ignored, mode 600).
"""
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from tre import access, policy  # noqa: E402

ENV_FILE = Path(os.environ.get("TRE_ENV_FILE") or HERE / "tre.env")


def _dotenv():
    out = {}
    for line in ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []:
        k, sep, v = line.partition("=")
        if sep and not k.strip().startswith("#"):
            out[k.strip()] = v.split(" #", 1)[0].strip()
    return out


ENV = _dotenv() | {k: v for k, v in os.environ.items() if k.startswith(("TRE_", "VMS_"))}


def C(key, default=None):
    v = ENV.get(key) or default
    if v is None:
        raise SystemExit(f"set {key} in {ENV_FILE.name} (see tre.env.example)")
    return v


VMS = "https://" + C("TRE_VMS").removeprefix("https://").rstrip("/")
ADMIN = (ENV.get("VMS_ADMIN_USER", "admin"), ENV["VMS_ADMIN_PASSWORD"]) if ENV.get("VMS_ADMIN_PASSWORD") else None
TENANT = C("TRE_TENANT", "tre")
TENANT_ADMIN = ENV.get("TRE_TENANT_ADMIN_USER") or TENANT + "-admin"
STATE = HERE / C("TRE_STATE_FILE", ".state.json")
P = C("TRE_BUCKET_PREFIX", "")                      # bucket names are unique across the cluster
OBJECTS, ASSURE, KAFKA = P + "airlock", P + "records", P + "kafka"
POOL = C("TRE_POOL", TENANT + "-protocols")
POOL_IPS = C("TRE_POOL_VIPS", "")                    # first-last; needed only when creating the pool
S3_ENDPOINT = C("TRE_S3_ENDPOINT")
VIEW_POLICY, ROLE, SVC, SVC_UID = TENANT + "-s3", TENANT + "-role", "tre-svc", 8600
EVENTS, DEFAULT_TOPIC, DLT = "tre-events", "default", "default-dlt"
TRIGGER_S3, TRIGGER_NFS, FUNCTION, PIPELINE = "tre-objects", "tre-objects-nfs", "tre-assess", "tre-pipeline"
REGISTRY = C("TRE_REGISTRY")                          # host:port, reachable from the compute cluster
REGISTRY_PREFIX = C("TRE_REGISTRY_PREFIX", "tre")
REGISTRY_TLS = C("TRE_REGISTRY_TLS", "true") == "true"
# The registry as DataEngine records it. A registry inside the compute cluster (a devvm's, on the node's port
# 5050) is pulled by the nodes as localhost:5050, which VMS itself can't reach: then it isn't "accessible to
# DataEngine", and VMS skips its reachability check.
REGISTRY_NAME = C("TRE_REGISTRY_NAME", "tre-registry")
REGISTRY_DE_URL = ENV.get("TRE_REGISTRY_DE_URL") or (f"https://{REGISTRY}" if REGISTRY_TLS else f"http://{REGISTRY}")
REGISTRY_DE_ACCESSIBLE = C("TRE_REGISTRY_DE_ACCESSIBLE", "true") == "true"
KUBECONFIG = os.path.expanduser(C("TRE_KUBECONFIG"))
K8S_API = ENV.get("TRE_K8S_API")                      # set: link this cluster; unset: use the tenant's own
K8S_NAME, K8S_NS = C("TRE_K8S_NAME", TENANT + "-k8s"), C("TRE_K8S_NAMESPACE", TENANT + "-dataengine")
VAST_BUILDER = C("TRE_VAST_BUILDER", "vastdataorg/vast-builder:v5.5.0-sp2")
PORTAL_NS, PORTAL_PORT = "tre-portal", int(C("TRE_PORTAL_NODE_PORT", "30092"))
MODEL = {k: ENV.get(f"TRE_MODEL{s}", "") for k, s in (("url", "_URL"), ("model", ""), ("hosts", "_HOSTS"), ("key", "_KEY"))}


def log(m):
    print(f"[tre] {m}", flush=True)


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(**kv):
    STATE.write_text(json.dumps(load_state() | kv, indent=2))
    STATE.chmod(0o600)


def tenant_admin_pw():
    pw = ENV.get("TRE_TENANT_ADMIN_PASSWORD") or load_state().get("tenant_admin_password")
    if not pw:
        if not ADMIN:
            raise SystemExit("set TRE_TENANT_ADMIN_PASSWORD (the developer tenant's admin)")
        pw = secrets.token_urlsafe(18) + "-Aa1"
        save_state(tenant_admin_password=pw)
    return pw


_tok = {}


def token():
    if time.time() - _tok.get("at", 0) > 600:
        r = requests.post(f"{VMS}/api/token/{TENANT}", data={"username": TENANT_ADMIN, "password": tenant_admin_pw()},
                          verify=False, timeout=30)
        if not r.ok:
            raise SystemExit(f"tenant token -> HTTP {r.status_code}: {r.text[:300]}")
        _tok.update(h={"Authorization": "Bearer " + r.json()["access"]}, at=time.time())
    return _tok["h"]


def vms(method, path, as_admin=True, ok=(), **kw):
    auth = {"auth": ADMIN} if (ADMIN and as_admin) else {"headers": token()}
    r = requests.request(method, f"{VMS}/api/{path.lstrip('/')}", verify=False, timeout=60, **auth, **kw)
    if not r.ok and r.status_code not in ok:
        raise SystemExit(f"VMS {method} {path} -> HTTP {r.status_code}: {r.text[:600]}")
    return r.json() if r.text and r.ok else None


def vms_list(endpoint, **q):
    res = vms("GET", endpoint, params=q)
    return res["results"] if isinstance(res, dict) and "results" in res else res


def vms_one(endpoint, **q):
    return next((r for r in vms_list(endpoint, **q) if all(str(r.get(k)) == str(v) for k, v in q.items())), None)


def de(method, path, ok404=False, **kw):
    r = requests.request(method, f"{VMS}/api/latest/dataengine{path}", headers=token(), verify=False, timeout=120, **kw)
    if ok404 and r.status_code == 404:
        return None
    if not r.ok:
        raise SystemExit(f"DE {method} {path} -> HTTP {r.status_code}: {r.text[:1200]}")
    return r.json() if r.text else None


def de_list(path):
    res = de("GET", path)
    return res.get("data", res) if isinstance(res, dict) else res


def de_find(path, name):
    return next((o for o in de_list(path) if o.get("name") == name), None)


def wait(what, fn, timeout=900, every=5):
    t0 = time.time()
    while not (v := fn()):
        if time.time() - t0 > timeout:
            raise SystemExit(f"timed out waiting for {what}")
        time.sleep(every)
    return v


def run(*cmd, **kw):
    log("$ " + " ".join(cmd))
    return subprocess.run(cmd, check=True, **kw)


def kubectl(*a, **kw):
    return run("kubectl", "--kubeconfig", KUBECONFIG, *a, **kw)


def tid():
    t = vms_one("tenants/", name=TENANT)
    if not t:
        raise SystemExit(f"tenant {TENANT} missing")
    return t["id"]


# ---------------------------------------------------------------- the platform team's part (cluster admin)

def step_tenant():
    t = vms_one("tenants/", name=TENANT)
    if not t and not ADMIN:
        raise SystemExit(f"tenant {TENANT} not visible: check TRE_TENANT with your platform team")
    t = t or vms("POST", "tenants/", json={"name": TENANT})
    if ADMIN and t.get("local_provider_title") in (None, "default"):
        # the tenant's own local provider: a tenant admin can't create users in the cluster's default one
        lp = vms_one("localproviders/", name=TENANT + "-local") or vms("POST", "localproviders/", json={"name": TENANT + "-local"})
        t = vms("PATCH", f"tenants/{t['id']}/", json={"local_provider_id": lp["id"]})
    # NFSv4 element triggers need NFSv4 delegations off. VAST 5.5 sets that per view (step_views); 5.6 keeps it on
    # the tenant, where only a cluster admin can change it (in a developer tenant, ask the platform team).
    if ADMIN and t.get("allowed_delegations") not in (None, "NONE"):
        t = vms("PATCH", f"tenants/{t['id']}/", json={"allowed_delegations": "NONE"})
    log(f"tenant {TENANT}: id {t['id']}, local provider {t.get('local_provider_id')}, NFSv4 delegations {t.get('allowed_delegations', 'per view')}")


def step_pool():
    p = vms_one("vippools/", name=POOL)
    if not p:
        if not ADMIN or not POOL_IPS:
            raise SystemExit(f"VIP pool {POOL} missing: set TRE_POOL (made by the platform team) or TRE_POOL_VIPS")
        first, _, last = POOL_IPS.partition("-")
        p = vms("POST", "vippools/", json={"name": POOL, "role": "PROTOCOLS", "subnet_cidr": int(C("TRE_VIP_CIDR", "24")),
                                           "ip_ranges": [[first, last or first]], "port_membership": "ALL", "tenant_id": tid()})
    log(f"vip pool {POOL}: id {p['id']} {p.get('ip_ranges') or p.get('ranges_summary')}")


def step_admin():
    if ADMIN:
        role = vms_one("roles/", name=ROLE) or vms("POST", "roles/", json={
            "name": ROLE, "tenant_id": tid(), "permissions_list": [f"{op}_{r}" for op in ("create", "view", "edit", "delete")
                                                                   for r in ("applications", "database", "events", "hardware", "logical",
                                                                             "monitoring", "security", "settings", "support")]})
        if not vms_one("managers/", username=TENANT_ADMIN):
            vms("POST", "managers/", json={"username": TENANT_ADMIN, "password": tenant_admin_pw(), "password_expiration_disabled": True,
                                           "user_type": "TENANT_ADMIN", "tenant_id": tid(), "is_temporary_password": False,
                                           "roles": [role["id"]]})
    token()
    log(f"tenant admin {TENANT_ADMIN}: ok")


# ---------------------------------------------------------------- inside the tenant

def _user(name, uid):
    t = vms_one("tenants/", name=TENANT)
    u = vms_one("users/", name=name) or vms("POST", "users/", json={"name": name, "uid": uid,
                                                                    "local_provider_id": t["local_provider_id"]})
    keys = load_state().get("keys", {})
    if name not in keys:
        r = requests.post(f"{VMS}/api/users/{u['id']}/access_keys/", verify=False, timeout=60, json={"tenant_id": tid()},
                          **({"auth": ADMIN} if ADMIN else {"headers": token()}))
        r.raise_for_status()
        k = r.json()
        keys[name] = {"access": k["access_key"], "secret": k["secret_key"]}
        save_state(keys=keys)
    return u


def _attach(user, name, doc):
    pol = vms_one("s3policies/", name=name)
    if not pol:
        pol = vms("POST", "s3policies/", json={"name": name, "policy": json.dumps(doc), "tenant_id": tid(), "enabled": True})
    elif json.loads(pol["policy"]) != doc:
        pol = vms("PATCH", f"s3policies/{pol['id']}/", json={"policy": json.dumps(doc)})
    # identity policies are kept per tenant: PATCH users/<id> would set the default tenant's
    have = (vms("GET", f"users/{user['id']}/tenant_data/", params={"tenant_id": tid()}) or {}).get("s3_policies_ids") or []
    if pol["id"] not in have:
        vms("PATCH", f"users/{user['id']}/tenant_data/", json={"tenant_id": tid(), "s3_policies_ids": have + [pol["id"]]})
    return pol


def step_catalog():
    """VAST Catalog finds the files nobody has assessed. It is one switch for the whole cluster (cluster admin);
    in a developer tenant, ask the platform team to turn it on."""
    if not ADMIN:
        log("catalog: not changed (no cluster admin login); the backlog falls back to listing the bucket")
        return
    cfg = vms_list("bigcatalogconfig/")
    if cfg and not cfg[0].get("enable"):
        vms("PATCH", f"bigcatalogconfig/{cfg[0]['id']}/", json={"enable": True})
    log(f"catalog: enabled, snapshot every {cfg[0]['frames'][0]['every'] if cfg else '?'}")


def step_identities():
    """The service identity (owns the buckets, assesses, writes records and tags) and one VAST user per demo
    person, whose identity policy is the access rule: reads only where the object's tags allow."""
    if not vms_one("viewpolicies/", name=VIEW_POLICY):
        vms("POST", "viewpolicies/", json={"name": VIEW_POLICY, "flavor": "S3_NATIVE", "tenant_id": tid(), "auth_source": "PROVIDERS"})
    svc = _user(SVC, SVC_UID)
    arns = [a for b in (OBJECTS, ASSURE, KAFKA) for a in (f"arn:aws:s3:::{b}", f"arn:aws:s3:::{b}/*")]
    _attach(svc, "tre-svc-s3", {"Version": "2012-10-17", "Statement": [
        {"Sid": "Buckets", "Effect": "Allow", "Action": "s3:*", "Resource": arns}]})
    for i, p in enumerate(policy.people().values()):
        u = _user(f"p-{p['id']}", SVC_UID + 1 + i)
        _attach(u, f"tre-{p['id']}", access.identity_policy(p, OBJECTS))
    log(f"service {SVC} and {len(policy.people())} people: users, keys and identity policies")


def step_views():
    pol = vms_one("viewpolicies/", name=VIEW_POLICY)
    pool = vms_one("vippools/", name=POOL)
    for path, protocols, extra in ((f"/{KAFKA}", ["KAFKA", "S3", "DATABASE"], {"kafka_vip_pools": [pool["id"]]}),
                                   (f"/{OBJECTS}", ["S3", "NFS", "NFS4"], {"allowed_delegations": "NONE"}),
                                   (f"/{ASSURE}", ["DATABASE", "S3"], {})):
        v = vms_one("views/", path=path, tenant_id=tid())
        if not v:
            body = {"path": path, "bucket": path[1:], "bucket_owner": SVC, "policy_id": pol["id"], "tenant_id": tid(),
                    "protocols": protocols, "create_dir": True, **extra}
            r = requests.post(f"{VMS}/api/views/", verify=False, timeout=60, json=body,
                              **({"auth": ADMIN} if ADMIN else {"headers": token()}))
            if not r.ok and "NFS" in protocols:
                log(f"view {path} with NFS refused ({r.text[:160]}); S3 only")
                r = requests.post(f"{VMS}/api/views/", verify=False, timeout=60, json=body | {"protocols": ["S3"]},
                                  **({"auth": ADMIN} if ADMIN else {"headers": token()}))
            if not r.ok:
                raise SystemExit(f"view {path} -> {r.status_code}: {r.text[:500]}")
            v = r.json()
        log(f"view {path}: {v['protocols']}")


def step_topics():
    for name in (DEFAULT_TOPIC, DLT, EVENTS):
        vms("POST", "topics/", ok=(400, 409), json={"database_name": KAFKA, "schema_name": "kafka_topics", "name": name,
                                                   "topic_partitions": 4, "retention_ms": 604800000, "tenant_id": tid()})
    log(f"topics in {KAFKA}: {[t['name'] for t in vms_list('topics/', database_name=KAFKA, tenant_id=tid())]}")


def step_dataengine():
    st = (de("GET", "/data-engine", ok404=True) or {}).get("setup", {})
    if st.get("status") in (None, "not_started", "error"):
        de("POST", "/data-engine", json={"kafka_broker": {"type": "Internal", "name": KAFKA},
                                         "default_topic_name": DEFAULT_TOPIC, "dead_letter_topic_name": DLT})
    def done():
        x = de("GET", "/data-engine")["setup"]
        if x.get("status") == "error":
            raise SystemExit(f"DataEngine setup failed: {x}")
        return x if x.get("status") == "completed" else None
    s = wait("DataEngine setup", done)
    log(f"DataEngine on {TENANT}: {s.get('status')}")


def step_compute():
    """Link an external Kubernetes cluster (TRE_K8S_API), or use the one already linked to the tenant."""
    if not K8S_API:
        ks = de_list("/kubernetes-clusters")
        if not ks and ADMIN:
            # VAST-managed compute: attach the tenant to the cluster's compute cluster, which gives it a namespace
            # there and a Kubernetes cluster object in DataEngine
            cc = vms_list("computeclusters/")
            if not cc:
                raise SystemExit("no compute cluster on this VAST cluster: set TRE_K8S_API to link your own")
            r = vms("POST", f"computeclusters/{cc[0]['id']}/tenants/bulk", json={"tenants_to_add": [tid()]})
            task = (r or {}).get("async_task", {}).get("id")
            if task:
                wait("tenant attach", lambda: vms("GET", f"vtasks/{task}/").get("state") == "COMPLETED", timeout=1200, every=10)
            ks = wait("the tenant's Kubernetes cluster in DataEngine", lambda: de_list("/kubernetes-clusters"), timeout=600, every=10)
        if not ks:
            raise SystemExit("no Kubernetes cluster linked to the tenant: set TRE_K8S_API, or ask the platform team")
        log(f"compute: {ks[0]['name']} ({ks[0].get('status')}) ns {ks[0].get('namespaces')}")
        return
    import yaml
    if subprocess.run(["kubectl", "--kubeconfig", KUBECONFIG, "get", "ns", K8S_NS], capture_output=True).returncode:
        kubectl("create", "namespace", K8S_NS)
    kc = yaml.safe_load(Path(KUBECONFIG).read_text())
    cl, us = kc["clusters"][0]["cluster"], kc["users"][0]["user"]
    cred = de_find("/mtls-authentication-credentials", K8S_NAME + "-mtls") or de("POST", "/mtls-authentication-credentials", json={
        "name": K8S_NAME + "-mtls", "certificate_authority_b64": cl["certificate-authority-data"],
        "client_certificate_b64": us["client-certificate-data"], "client_key_b64": us["client-key-data"]})
    k = de_find("/kubernetes-clusters", K8S_NAME) or de("POST", "/kubernetes-clusters", json={
        "name": K8S_NAME, "kube_api_url": K8S_API, "mtls_credentials_guid": cred["guid"], "namespaces": [K8S_NS]})
    log(f"compute: {K8S_NAME} linked ({k.get('status')})")


def kube():
    return de_list("/kubernetes-clusters")[0]


def step_wheels():
    build = HERE / "build"
    wheels, img = build / "wheels", build / "vast-builder"
    shutil.rmtree(wheels, ignore_errors=True)
    shutil.rmtree(img, ignore_errors=True)
    wheels.mkdir(parents=True)
    run("skopeo", "copy", "-q", "--override-os", "linux", "--override-arch", "amd64", f"docker://docker.io/{VAST_BUILDER}", f"dir:{img}")
    assets = "/cnb/buildpacks/vast-buildpack/1.0.0/assets/"
    for layer in img.iterdir():
        names = subprocess.run(["tar", "-tzf", str(layer)], capture_output=True, text=True).stdout.split()
        whls = [n for n in names if n.startswith(assets) and n.endswith(".whl")]
        if whls:
            subprocess.run(["tar", "-xzf", str(layer), "-C", str(wheels), "--strip-components", "6", *whls], check=True, capture_output=True)
            break
    got = sorted(w.name for w in wheels.glob("*.whl"))
    if len(got) != 2:
        raise SystemExit(f"expected the SDK and runtime wheels in {VAST_BUILDER}, found {got}")
    log(f"wheels: {got}")


def _tag(files):
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f.read_bytes())
    return "v-" + h.hexdigest()[:10]


def _push(context: Path, repo: str, tag: str, smoke: str | None = None) -> str:
    oci = HERE / "build" / f"{repo.replace('/', '_')}.oci.tar"
    run("docker", "buildx", "build", "--platform", "linux/amd64", "--provenance=false", "--output", f"type=oci,dest={oci}", str(context))
    if smoke:
        run("docker", "buildx", "build", "--quiet", "--platform", "linux/amd64", "--load", "-t", "tre-smoke", str(context),
            stdout=subprocess.DEVNULL)
        run("docker", "run", "--rm", "--platform", "linux/amd64", "--entrypoint", "python", "tre-smoke", "-c", smoke)
    run("skopeo", "copy", f"--dest-tls-verify={'true' if REGISTRY_TLS else 'false'}", f"oci-archive:{oci}",
        f"docker://{REGISTRY}/{REGISTRY_PREFIX}/{repo}:{tag}")
    r = requests.head(f"{'https' if REGISTRY_TLS else 'http'}://{REGISTRY}/v2/{REGISTRY_PREFIX}/{repo}/manifests/{tag}", timeout=10,
                      verify=False, headers={"Accept": "application/vnd.oci.image.manifest.v1+json, "
                                                       "application/vnd.docker.distribution.manifest.v2+json"})
    r.raise_for_status()
    return r.headers["Docker-Content-Digest"]


def _context(name: str, dockerfile: Path, with_wheels: bool) -> Path:
    ctx = HERE / "build" / name
    shutil.rmtree(ctx, ignore_errors=True)
    ctx.mkdir(parents=True)
    for d in ("tre", "policies", "portal", "function"):
        shutil.copytree(ROOT / d, ctx / "app" / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (ctx / "app" / "deploy").mkdir()
    for f in ("__init__.py", "vaststore.py"):
        shutil.copy(HERE / f, ctx / "app" / "deploy" / f)
    if (ROOT / "data/synthetic/objects").exists() and name == "portal":
        shutil.copytree(ROOT / "data/synthetic/objects", ctx / "app" / "data/synthetic/objects")
    shutil.copy(dockerfile, ctx / "Dockerfile")
    if with_wheels:
        shutil.copytree(HERE / "build/wheels", ctx / "wheels")
    return ctx


def step_image():
    files = [*ROOT.joinpath("tre").glob("*.py"), *ROOT.joinpath("policies").glob("*.json"),
             ROOT / "function/main.py", HERE / "vaststore.py", HERE / "Dockerfile.function"]
    tag = _tag(files)
    ctx = _context("function", HERE / "Dockerfile.function", True)
    digest = _push(ctx, "tre-assess", tag, smoke="import sys; sys.path.insert(0, '/workspace'); "
                   "import vast.dataengine.runtime.main, main, docx, pypdf, cryptography; print('smoke ok')")
    save_state(function_image=f"{tag}@{digest}")
    log(f"function image {REGISTRY}/{REGISTRY_PREFIX}/tre-assess:{tag}")


def step_registry():
    k = kube()
    cr = de_find("/container-registries", REGISTRY_NAME) or de("POST", "/container-registries", json={
        "name": REGISTRY_NAME, "url": REGISTRY_DE_URL, "auth_type": "none",
        "is_accessible_to_data_engine": REGISTRY_DE_ACCESSIBLE,
        "primary_kubernetes_cluster": {"kubernetes_cluster_vrn": k["vrn"], "namespace": k["namespaces"][0]}})
    log(f"registry {cr['name']}: {cr['url']}")


def step_secrets():
    k, keys = kube(), load_state()["keys"]
    for name, entries in (("tre-s3", [{"key": "access-key", "value": keys[SVC]["access"]},
                                           {"key": "secret-key", "value": keys[SVC]["secret"]}]),
                          ("tre-model", [{"key": "api-key", "value": MODEL["key"] or "none"}])):
        de("POST", "/kubernetes-secrets", json={"kubernetes_cluster_vrn": k["vrn"], "namespace": k["namespaces"][0],
                                                "secret_name": name, "entries": entries})
    log("secrets tre-s3, tre-model: ok")


def step_trigger():
    for name, source in ((TRIGGER_S3, "S3"), (TRIGGER_NFS, "NFS4")):
        if de_find("/triggers/all", name):
            continue
        try:
            de("POST", "/triggers/element", json={"name": name, "broker": {"type": "Internal", "name": KAFKA}, "topic_name": EVENTS,
                                                  "source_types": [source],
                                                  "config": {"events": ["ObjectCreated:*"], "source_bucket_name": OBJECTS}})
        except SystemExit as e:
            if source != "NFS4":
                raise
            log(f"trigger {name}: refused for now ({str(e)[:160]}); re-run up trigger trigger")
    log(f"triggers: {[t['name'] for t in de_list('/triggers/all')]}")


def step_function():
    img = load_state()["function_image"]
    cr = de_find("/container-registries", REGISTRY_NAME)
    body = {"name": FUNCTION, "description": "Check an output against the output-checking rules", "architecture": "x86",
            "runtime": "python-3.11", "artifact_type": "image", "artifact_source": f"{REGISTRY_PREFIX}/tre-assess",
            "image_tag": img, "container_registry_vrn": cr["vrn"], "skip_image_validation": True}
    fn = de_find("/functions", FUNCTION)
    if not fn:
        de("POST", "/functions", json=body)
    elif (lambda r: r["image_tag"] != img or r.get("container_registry_vrn", cr["vrn"]) != cr["vrn"])(
            max(de_list(f"/functions/{fn['guid']}/revisions"), key=lambda r: r["revision_number"])):
        de("PUT", f"/functions/{fn['guid']}", json=body)
    log(f"function {FUNCTION}: {img}")


def step_pipeline():
    k = kube()
    trig = {t["name"]: t for t in de_list("/triggers/all") if t["name"] in (TRIGGER_S3, TRIGGER_NFS)}
    fn = de_find("/functions", FUNCTION)
    rev = max(de_list(f"/functions/{fn['guid']}/revisions"), key=lambda r: r["revision_number"])["revision_number"]
    env = [("TRE_S3_ENDPOINT", S3_ENDPOINT), ("TRE_BUCKET", OBJECTS), ("TRE_DB_BUCKET", ASSURE),
           ("NO_PROXY", S3_ENDPOINT.split("//")[-1].split(":")[0])]
    if MODEL["url"]:
        env += [("TRE_MODEL_URL", MODEL["url"]), ("TRE_MODEL", MODEL["model"]), ("TRE_MODEL_HOSTS", MODEL["hosts"])]
    names = {TRIGGER_S3: "objects", TRIGGER_NFS: "objects-nfs"}
    manifest = {"triggers": [{"name": names[n], "vrn": t["vrn"]} for n, t in trig.items()],
                "function_deployments": [{"name": "assess", "function_vrn": fn["vrn"], "revision": rev,
                                          "config": {"environment_variables": [{"name": a, "value": b} for a, b in env],
                                                     "secrets": ["tre-s3", "tre-model"]},
                                          "resources": {"min_cpu": "250m", "max_cpu": "1", "min_memory": "256Mi",
                                                        "max_memory": "1Gi", "timeout": 300}}],
                "links": [{"source": [names[n] for n in trig], "destination": ["assess"], "topic": trig[TRIGGER_S3]["topic"]}]}
    body = {"name": PIPELINE, "description": "Check each output written to the airlock", "kubernetes_cluster_vrn": k["vrn"],
            "namespace": k["namespaces"][0], "manifest": manifest}
    want = json.dumps(manifest, sort_keys=True)
    p = de_find("/pipelines", PIPELINE)
    changed = load_state().get("pipeline_manifest") != want
    if not p:
        p = de("POST", "/pipelines", json=body)
    elif changed:
        de("PUT", f"/pipelines/{p['guid']}", json=body)
    p = de("GET", f"/pipelines/{p['guid']}")
    if changed or p.get("status") != "Ready":
        de("POST", f"/pipeline/{p['guid']}/deploy")
        time.sleep(10)
    s = wait("pipeline Ready", lambda: (lambda x: x if x.get("status") == "Ready" else None)(de("GET", f"/pipelines/{p['guid']}")),
             timeout=900, every=10)
    save_state(pipeline_manifest=want)
    log(f"pipeline {PIPELINE}: {s['status']}")


def step_portal_image():
    files = [*ROOT.joinpath("tre").glob("*.py"), *ROOT.joinpath("portal").rglob("*.py"), ROOT / "portal/static/index.html",
             *ROOT.joinpath("policies").glob("*.json"), HERE / "vaststore.py", HERE / "Dockerfile.portal"]
    tag = _tag(files)
    digest = _push(_context("portal", HERE / "Dockerfile.portal", False), "tre-portal", tag)
    save_state(portal_image=f"{REGISTRY}/{REGISTRY_PREFIX}/tre-portal:{tag}@{digest}")
    log(f"portal image {tag}")


def step_portal():
    st = load_state()
    keys = st["keys"]
    people_keys = {p: keys[f"p-{p}"] for p in policy.people() if f"p-{p}" in keys}
    secret = {"s3-access-key": keys[SVC]["access"], "s3-secret-key": keys[SVC]["secret"], "vms-password": tenant_admin_pw(),
              "people-keys": json.dumps(people_keys), "model-key": MODEL["key"] or ""}
    if not st.get("signing_key"):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        pem = Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption()).decode()
        save_state(signing_key=pem)
    secret["signing-key"] = load_state()["signing_key"]
    manifest = (HERE / "portal.yaml").read_text()
    for k, v in {"IMAGE": st["portal_image"], "S3_ENDPOINT": S3_ENDPOINT, "OBJECTS": OBJECTS, "ASSURE": ASSURE, "VMS_URL": VMS,
                 "TENANT": TENANT, "TENANT_ADMIN": TENANT_ADMIN, "NODE_PORT": str(PORTAL_PORT), "MODEL_URL": MODEL["url"],
                 "MODEL": MODEL["model"], "MODEL_HOSTS": MODEL["hosts"], "NO_PROXY": S3_ENDPOINT.split("//")[-1].split(":")[0]}.items():
        manifest = manifest.replace("${%s}" % k, v)
    ns, rest = manifest.split("\n---\n", 1)
    kubectl("apply", "-f", "-", input=ns.encode())
    sec = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "tre-portal", "namespace": PORTAL_NS},
           "type": "Opaque", "stringData": secret}
    kubectl("apply", "-f", "-", input=json.dumps(sec).encode())
    kubectl("apply", "-f", "-", input=rest.encode())
    kubectl("-n", PORTAL_NS, "rollout", "restart", "deploy/portal")
    kubectl("-n", PORTAL_NS, "rollout", "status", "deploy/portal", "--timeout=300s")
    log(f"portal on <node>:{PORTAL_PORT}")


def step_seed():
    """Put the synthetic corpus in the objects view, as files already on the system: the backlog."""
    import boto3
    k = load_state()["keys"][SVC]
    s3 = boto3.client("s3", endpoint_url=S3_ENDPOINT, aws_access_key_id=k["access"], aws_secret_access_key=k["secret"],
                      region_name="us-east-1")
    root = ROOT / "data/synthetic/objects"
    n = 0
    for f in sorted(root.rglob("*")):
        if f.is_file():
            s3.upload_file(str(f), OBJECTS, str(f.relative_to(root)))
            n += 1
    log(f"seeded {n} objects into {OBJECTS}")


STEPS = [step_tenant, step_pool, step_admin, step_catalog, step_identities, step_views, step_topics, step_dataengine, step_compute,
         step_wheels, step_image, step_registry, step_secrets, step_trigger, step_function, step_pipeline,
         step_portal_image, step_portal]


def cmd_status():
    t = vms_one("tenants/", name=TENANT)
    print("tenant", TENANT, t and t["id"])
    if not t:
        return
    print("views", [(v["path"], v["protocols"]) for v in vms_list("views/", tenant_id=t["id"])])
    for path in ("/kubernetes-clusters", "/container-registries", "/triggers/all", "/functions", "/pipelines"):
        print(path, [(o.get("name"), o.get("status")) for o in de_list(path)])


def cmd_down():
    def tryit(what, fn):
        try:
            fn()
            log(f"deleted {what}")
        except (SystemExit, Exception) as e:  # noqa: BLE001
            log(f"skip {what}: {str(e)[:200]}")
    for path, name in (("/pipelines", PIPELINE), ("/functions", FUNCTION), ("/container-registries", REGISTRY_NAME)):
        o = de_find(path, name)
        if o:
            tryit(f"{path} {name}", lambda o=o, path=path: de("DELETE", f"{path}/{o['guid']}"))
    for t in de_list("/triggers/all"):
        if t["name"] in (TRIGGER_S3, TRIGGER_NFS):
            tryit(f"trigger {t['name']}", lambda t=t: de("DELETE", f"/triggers/{t['guid']}"))
    tryit(f"namespace {PORTAL_NS}", lambda: kubectl("delete", "namespace", PORTAL_NS, "--ignore-not-found"))
    log("views, users and the tenant are kept: delete them in VMS when the data is no longer needed")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "up":
        names = [s.__name__.removeprefix("step_") for s in STEPS] + ["seed"]
        last = sys.argv[2] if len(sys.argv) > 2 else None
        first = sys.argv[3] if len(sys.argv) > 3 else None
        if last == "seed":
            return step_seed()
        if last and last not in names:
            raise SystemExit(f"unknown step {last}; steps: {' '.join(names)}")
        go = first is None
        for s in STEPS:
            n = s.__name__.removeprefix("step_")
            go = go or n == first
            if go:
                log(f"--- {n}")
                s()
            if n == last:
                break
    elif cmd in ("status", "down"):
        globals()[f"cmd_{cmd}"]()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
