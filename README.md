# TRE assurance on the VAST Data Platform

A demonstration of assisted output checking in a trusted research environment (TRE), run where the data lives.
When a researcher asks to take an output out (a table, a model summary, a figure), the platform checks it against
the TRE's output-checking rules: small cells, direct identifiers, record-level data, dominance, differencing and
model residuals, each with the cell, column or line it applies to. An output checker decides. A release is signed
and bound to the exact bytes, and VAST lets the output out only to that project's researchers.

**The rules propose; an output checker decides.** This is a demonstrator, not an accredited TRE component.

> **Everything here is synthetic.** The Northvale TRE, its projects, researchers, output checkers and rules are
> invented; no real patient data is used. The rules loosely follow common statistical disclosure control practice.
> The VAST cluster is real: every trigger, function, record and refusal in the recording happens live on it.

## What it shows

| | |
|---|---|
| Airlock | Every output request is held; nothing leaves until it is released. VAST Catalog finds requests nobody has checked. |
| Checks | Deterministic rules with evidence; differencing compares outputs within a project. A researcher's own declaration is a claim to check. |
| Decisions | Researchers decide nothing. An output checker releases what the rules found safe, or withholds with feedback. An exception needs a reason and a second output checker; the data custodian may release one with an authority reference. |
| Release | Signed (Ed25519) over the output's hash, the release record and the decision; a changed file loses its release. |
| Egress | A release sets object tags; each researcher's VAST identity policy allows a read only for released outputs of their projects. |
| Rules change | Version 1.1 counts zeros as small cells; only the outputs it affects go back. |

## Try it

```bash
uv venv --python 3.12 && uv pip install pypdf python-docx cryptography pytest httpx fastapi "uvicorn[standard]" python-multipart boto3
.venv/bin/python scripts/make_corpus.py && .venv/bin/python -m pytest -q && .venv/bin/python -m tre.scorecard
```

With the rules alone, all 13 synthetic outputs get the expected recommendation, none too permissive. The corpus
exercises each case once: it checks behaviour, not accuracy on real outputs.

On VAST it needs a cluster with VAST DataEngine; it was recorded on VAST 5.6. Researchers
write outputs over S3: the NFS trigger isn't available on that build.
