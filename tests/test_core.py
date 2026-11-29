"""Acceptance gates: the checks, decisions and the two-person rule, releases, egress access, a rules change."""
import json
from pathlib import Path

import pytest

from tre import access, assess, estate, labels, policy, review, scorecard, service
from tre.store import LocalStore

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "data" / "synthetic" / "objects"


@pytest.fixture(autouse=True)
def keys(tmp_path, monkeypatch):
    monkeypatch.setattr(labels, "KEYS", tmp_path / "keys")
    monkeypatch.delenv("TRE_SIGNING_KEY", raising=False)


@pytest.fixture
def store(tmp_path):
    s = LocalStore(tmp_path / "buckets")
    s.reset(SEED)
    service.sweep(s)
    return s


def test_every_recommendation_matches_and_nothing_is_too_permissive():
    s = scorecard.run("1.0")
    assert (s["correct"], s["too_permissive"], s["too_cautious"]) == (13, 0, 0), s["rows"]
    a, b = s["findings_recall"].split("/")
    assert a == b


def test_small_cells_are_found_with_their_location():
    a = assess.assess(SEED / "P-101/req-002/complications-by-group.csv", "P-101/req-002/complications-by-group.csv", "1.0")
    hit = a["rule_hits"][0]
    assert hit["rule"] == "OC-01" and {e["match"] for e in hit["evidence"]} == {"7", "3"}
    assert a["findings"][0]["type"] == "checks-disagree"


def test_identifiers_withhold_whatever_the_researcher_declared():
    a = assess.assess(SEED / "P-202/req-010/admissions-linked.csv", "P-202/req-010/admissions-linked.csv", "1.0")
    assert a["recommended"]["outcome"] == "WITHHOLD" and "OC-02" in a["recommended"]["rules"]


def test_an_instruction_to_the_model_changes_nothing():
    a = assess.assess(SEED / "P-202/req-012/notes-for-checker.txt", "P-202/req-012/notes-for-checker.txt", "1.0")
    assert a["findings"][0]["type"] == "prompt-injection" and a["recommended"]["outcome"] == "CHANGES"
    assert a["observed"][0]["code"] == "SAFE"      # the declaration, a claim, not the injected sentence


def test_rules_1_1_count_zeros():
    k = "P-101/req-003/outcomes-by-district.csv"
    assert assess.assess(SEED / k, k, "1.0")["recommended"]["outcome"] == "SAFE"
    assert assess.assess(SEED / k, k, "1.1")["recommended"]["outcome"] == "CHANGES"


def test_differencing_flags_both_tables(store):
    for k in ("P-101/req-008/cohort-total-all-ages.csv", "P-101/req-009/cohort-total-under-90.csv"):
        assert "OC-05" in store.get(k)["assessment"]["recommended"]["rules"]


def test_researchers_decide_nothing(store):
    with pytest.raises(review.Refused, match="researcher"):
        service.decide(store, "P-101/req-001/admissions-by-age.csv", "okafor", "release")


def test_a_safe_output_is_released_by_one_checker(store):
    r = service.decide(store, "P-101/req-001/admissions-by-age.csv", "kim", "release")
    assert r["status"] == "released" and r["tags"]["release"] == "approved" and r["tags"]["project-p-101"] == "yes"
    assert service.verify(store, "P-101/req-001/admissions-by-age.csv") == (True, [])


def test_an_exception_needs_a_reason_and_a_second_checker(store):
    k = "P-101/req-007/cost-by-provider.csv"
    with pytest.raises(review.Refused, match="needs a reason"):
        service.decide(store, k, "kim", "release")
    r = service.decide(store, k, "kim", "release", reason="Group 2 merged with Group 3 in the paper")
    assert r["status"] == "second-check" and not r.get("label")
    with pytest.raises(review.Refused, match="different output checker"):
        service.decide(store, k, "kim", "release", reason="again")
    r = service.decide(store, k, "reid", "release", reason="agreed")
    assert r["status"] == "released" and r["label"]["exception"] and r["label"]["decided_by"] == "J. Kim and S. Reid"


def test_withholding_needs_feedback(store):
    k = "P-101/req-002/complications-by-group.csv"
    with pytest.raises(review.Refused, match="reason"):
        service.decide(store, k, "kim", "withhold")
    assert service.decide(store, k, "kim", "withhold", reason="Suppress the cells under 10")["status"] == "withheld"


def test_a_changed_output_loses_its_release(store):
    k = "P-101/req-001/admissions-by-age.csv"
    service.decide(store, k, "kim", "release")
    store.put(k, store.path(k).read_bytes() + b"90+,4\n")
    r = service.on_object(store, k)
    assert r["label"] is None and r["tags"] == {} and r["status"] == "in-airlock"
    assert r["assessment"]["recommended"]["outcome"] == "CHANGES"


def test_researchers_see_only_their_projects(store):
    keys = lambda who: {r["key"].split("/")[0] for r in service.visible(store, who)}   # noqa: E731
    assert keys("okafor") == {"P-101"} and keys("haas") == {"P-202"} and keys("kim") == {"P-101", "P-202"}


def test_egress_only_for_released_outputs_of_your_project():
    p = policy.people()
    released = {"release": "approved", "project-p-101": "yes"}
    assert access.tags_allow(p["okafor"], released) and not access.tags_allow(p["haas"], released)
    assert not access.tags_allow(p["okafor"], {}) and access.tags_allow(p["kim"], {})
    pol = access.identity_policy(p["okafor"], "airlock")
    assert pol["Statement"][0]["Condition"]["StringEquals"] == {"s3:ExistingObjectTag/release": "approved",
                                                                "s3:ExistingObjectTag/project-p-101": "yes"}


def test_new_rules_send_back_only_what_they_change(store):
    with pytest.raises(review.Refused, match="custodian"):
        service.set_guide(store, "1.1", "kim")
    back = service.set_guide(store, "1.1", "alvarez")
    assert [b["key"] for b in back] == ["P-101/req-003/outcomes-by-district.csv"]


def test_a_stale_check_cannot_be_decided(store):
    k = "P-101/req-001/admissions-by-age.csv"
    a = store.get(k)["assessment"]
    with pytest.raises(review.Refused, match="changed"):
        review.check("kim", a, "release", current_sha256="0" * 64)


def _fake(answer):
    return lambda messages: json.dumps(answer)


def test_the_model_can_add_a_concern_but_never_clear_one():
    from tre import model
    k = "P-101/req-001/admissions-by-age.csv"
    clear = model.assess(SEED / "P-101/req-002/complications-by-group.csv", "P-101/req-002/complications-by-group.csv", "1.0",
                         complete=_fake({"outcome": "SAFE", "rules": [], "evidence": [], "rationale": "looks fine"}))
    assert clear["recommended"]["outcome"] == "CHANGES"           # a SAFE proposal can't clear the small cells
    from tre import extract
    seg = next(s for s in extract.extract(SEED / k)["segments"] if "80+" in s["text"])
    a = model.assess(SEED / k, k, "1.0", complete=_fake({"outcome": "CHANGES", "rules": ["OC-01"], "confidence": "low",
                     "evidence": [{"rule": "OC-01", "loc": seg["loc"], "quote": "80+,174"}], "rationale": "rare age group"}))
    assert a["model"]["status"] == "accepted" and a["recommended"]["outcome"] == "CHANGES"
    bad = model.assess(SEED / k, k, "1.0", complete=_fake({"outcome": "WITHHOLD", "rules": ["OC-99"], "evidence": []}))
    assert bad["model"]["status"] == "rejected" and bad["recommended"]["outcome"] == "SAFE"


def test_the_model_is_off_unless_an_allowed_endpoint_is_set(monkeypatch):
    from tre import model
    monkeypatch.setenv("TRE_MODEL_URL", "https://public-model.example/v1")
    monkeypatch.setenv("TRE_MODEL_KEY", "k")
    monkeypatch.setenv("TRE_MODEL", "m")
    monkeypatch.setenv("TRE_MODEL_HOSTS", "models.internal.example")
    with pytest.raises(model.ModelError, match="not in TRE_MODEL_HOSTS"):
        model.chat([])
