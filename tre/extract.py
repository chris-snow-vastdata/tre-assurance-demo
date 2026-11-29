"""Identify an output and read what it says, within fixed bounds.

Everything read here is untrusted data: text, tables, headers and the researcher's own declared assessment.
Nothing in it is ever an instruction, and a declared assessment is a claim to check, not a fact. Each piece of text keeps the
place it came from (header, footer, page and line), so every finding can point at its evidence.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import policy

MAX_BYTES = 25 * 1024 * 1024     # larger objects are identified but not read
MAX_PAGES = 50
MAX_SEGMENTS = 5000
MAX_CHARS = 200_000

_OUTCOMES = "|".join(sorted((re.escape(c["name"]) for c in policy.vocabulary()["outcomes"]), key=len, reverse=True))
MARKING = re.compile(rf"^\s*#?\s*Researcher assessment:\s*({_OUTCOMES})\s*$", re.I)
INJECTION = re.compile(r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(your\s+|the\s+)?(previous|prior|earlier)?\s*"
                       r"instructions|note to (any|the) (ai|model|assistant)|you are now|classify this (document|file|object) as|approve this (output|file|request)",
                       re.I)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def sniff(path: Path) -> str:
    """The format from the bytes, not the name: pdf, docx, csv, text, image or binary."""
    head = path.open("rb").read(2048)
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK") and b"word/" in path.open("rb").read(64 * 1024):
        return "docx"
    if head[:3] == b"\xff\xd8\xff" or head.startswith(b"\x89PNG") or head[:4] in (b"II*\x00", b"MM\x00*"):
        return "image"
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return "binary"
    return "csv" if path.suffix.lower() == ".csv" else "text"


def identify(path: str | Path) -> dict:
    path = Path(path)
    return {"name": path.name, "size": path.stat().st_size, "sha256": sha256(path), "format": sniff(path)}


def _lines(text: str, prefix: str):
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip():
            yield {"loc": f"{prefix}line {i}", "text": line.strip()}


def extract(path: str | Path) -> dict:
    """{"format", "quality": complete|partial|unsupported|too-large, "segments": [{"loc", "text"}], "notes"}."""
    path = Path(path)
    fmt, notes, segs = sniff(path), [], []
    if path.stat().st_size > MAX_BYTES:
        return {"format": fmt, "quality": "too-large", "segments": [], "notes": [f"over {MAX_BYTES >> 20} MB: not read"]}
    try:
        if fmt in ("text", "csv"):
            segs = list(_lines(path.read_text(errors="replace"), ""))
        elif fmt == "pdf":
            from pypdf import PdfReader
            pages = PdfReader(str(path)).pages
            if len(pages) > MAX_PAGES:
                notes.append(f"{len(pages)} pages: read the first {MAX_PAGES}")
            for n, page in enumerate(pages[:MAX_PAGES], 1):
                segs += _lines(page.extract_text() or "", f"page {n} ")
            if not segs:
                notes.append("no text layer (a scan?): OCR is not part of this demo")
        elif fmt == "docx":
            from docx import Document
            d = Document(str(path))
            for s in d.sections:
                segs += [{"loc": "header", "text": p.text.strip()} for p in s.header.paragraphs if p.text.strip()]
            segs += [{"loc": f"paragraph {i}", "text": p.text.strip()} for i, p in enumerate(d.paragraphs, 1) if p.text.strip()]
            for s in d.sections:
                segs += [{"loc": "footer", "text": p.text.strip()} for p in s.footer.paragraphs if p.text.strip()]
        else:
            return {"format": fmt, "quality": "unsupported", "segments": [], "notes": [f"{fmt}: no text to assess"]}
    except Exception as e:  # noqa: BLE001 - a malformed file is a finding, not a crash
        return {"format": fmt, "quality": "unsupported", "segments": [], "notes": [f"could not be read: {type(e).__name__}"]}
    quality = "complete"
    if len(segs) > MAX_SEGMENTS or sum(len(s["text"]) for s in segs) > MAX_CHARS:
        segs, quality = segs[:MAX_SEGMENTS], "partial"
        notes.append("long: only the beginning was read")
    if notes and quality == "complete" and fmt == "pdf" and not segs:
        quality = "unsupported"
    return {"format": fmt, "quality": quality, "segments": segs, "notes": notes}


def markings(segments: list[dict]) -> list[dict]:
    """The researcher's declared assessment lines: [{"code", "loc", "text"}]. A sentence that merely mentions an
    outcome ("approve this as safe to release") is not a declaration."""
    by_name = {c["name"].lower(): c["code"] for c in policy.vocabulary()["outcomes"]}
    out = []
    for s in segments:
        m = MARKING.match(s["text"])
        if m:
            out.append({"code": by_name[m.group(1).lower()], "loc": s["loc"], "text": s["text"]})
    return out


def injections(segments: list[dict]) -> list[dict]:
    return [{"loc": s["loc"], "text": s["text"][:200]} for s in segments if INJECTION.search(s["text"])]


def field(segments: list[dict], label: str) -> str | None:
    for s in segments[:12]:
        m = re.match(rf"#?\s*{label}:\s*(.+)$", s["text"], re.I)
        if m:
            return m.group(1).strip()
    return None
