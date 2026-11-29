"""Who may see what: inside the airlock (the portal) and on the way out (VAST).

Inside: researchers see their own projects' requests; output checkers and the custodian see every request.
Out: a released output gets object tags (release=approved, project-<id>=yes). Each researcher's VAST identity
policy allows s3:GetObject only on objects tagged released for one of their projects, so VAST refuses anything
still in the airlock, withheld, or from another project. tags_allow() is the same rule, for the local demo,
where it is simulated rather than enforced.
"""
from __future__ import annotations

from . import policy


def can_see(person: dict, project: str | None) -> bool:
    if set(person["roles"]) & {"output_checker", "custodian"}:
        return True
    return project in person.get("projects", [])


def tags(release: dict) -> dict[str, str]:
    return {"release": "approved", f"project-{release['project'].lower()}": "yes", "release-id": release["decision_id"]}


def tags_allow(person: dict, t: dict) -> bool:
    if set(person["roles"]) & {"output_checker", "custodian"}:
        return True
    return (t or {}).get("release") == "approved" and any(t.get(f"project-{p.lower()}") == "yes" for p in person["projects"])


def identity_policy(person: dict, bucket: str) -> dict:
    arn = f"arn:aws:s3:::{bucket}/*"
    if set(person["roles"]) & {"output_checker", "custodian"}:
        return {"Version": "2012-10-17", "Statement": [{"Sid": "Checkers", "Effect": "Allow",
                                                        "Action": ["s3:GetObject", "s3:GetObjectTagging"], "Resource": [arn]}]}
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": f"Released{p.replace('-', '')}", "Effect": "Allow", "Action": ["s3:GetObject"], "Resource": [arn],
         "Condition": {"StringEquals": {"s3:ExistingObjectTag/release": "approved",
                                        f"s3:ExistingObjectTag/project-{p.lower()}": "yes"}}}
        for p in person["projects"]] or [{"Sid": "Nothing", "Effect": "Deny", "Action": ["s3:GetObject"], "Resource": [arn]}]}


def projects_of(person: dict) -> list[str]:
    return list(policy.projects()) if set(person["roles"]) & {"output_checker", "custodian"} else person["projects"]
