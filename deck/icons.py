"""The corporate template's icon library, by name: find an icon on the template's icon slides and copy it,
vector shapes and all, onto another slide at a given position and size.

Each icon on those slides is a group, freeform or picture with its label in a text box just below it.
"""
from __future__ import annotations

import copy
import re

from pptx.util import Emu, Inches

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def index(prs, first: int = 24, last: int = 35) -> dict[str, tuple]:
    """{label: (slide, shape)} for every icon on the template's icon slides (1-based, inclusive)."""
    out = {}
    for n in range(first, last + 1):
        s = prs.slides[n - 1]
        shapes = list(s.shapes)
        labels = [sh for sh in shapes if sh.has_text_frame and sh.text_frame.text.strip() and not sh.is_placeholder]
        icons = [sh for sh in shapes if sh.shape_type in (5, 6, 13) and not (sh.has_text_frame and sh.text_frame.text.strip())]
        for ic in icons:
            cx, bottom = ic.left + ic.width / 2, ic.top + ic.height
            best = None
            for lb in labels:
                lx = lb.left + lb.width / 2
                dy = lb.top - bottom
                if abs(lx - cx) < Inches(0.55) and -Inches(0.1) < dy < Inches(0.6):
                    if not best or dy < best[0]:
                        best = (dy, lb)
            if best:
                name = _norm(best[1].text_frame.text)
                out.setdefault(name, (s, ic))
    return out


def place(slide, icons: dict, name: str, x: float, y: float, size: float, color=None):
    """Copy the named icon onto slide, fitted into a size x size box at (x, y) inches; optionally recolour its
    lines and fills (vector icons only)."""
    src_slide, src = icons[_norm(name)]
    el = copy.deepcopy(src._element)
    for blip in el.iter(f"{A}blip"):           # pictures: carry the image across
        rid = blip.get(f"{R}embed")
        part = src_slide.part.related_part(rid)
        blip.set(f"{R}embed", slide.part.relate_to(part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"))
    w, h = src.width, src.height
    scale = Inches(size) / max(w, h)
    nw, nh = int(w * scale), int(h * scale)
    off_x, off_y = Inches(x) + (Inches(size) - nw) // 2, Inches(y) + (Inches(size) - nh) // 2
    xfrm = el.find(f".//{A}xfrm")
    xfrm.find(f"{A}off").set("x", str(off_x))
    xfrm.find(f"{A}off").set("y", str(off_y))
    xfrm.find(f"{A}ext").set("cx", str(nw))
    xfrm.find(f"{A}ext").set("cy", str(nh))
    if color is not None:
        hexv = str(color)
        for tag in ("ln", "solidFill"):
            pass
        for clr in el.iter(f"{A}srgbClr"):
            clr.set("val", hexv)
        for sch in list(el.iter(f"{A}schemeClr")):
            parent = sch.getparent()
            new = parent.makeelement(f"{A}srgbClr", {"val": hexv})
            parent.replace(sch, new)
    slide.shapes._spTree.append(el)  # noqa: SLF001
    return el


def names(icons: dict) -> list[str]:
    return sorted(icons)


if __name__ == "__main__":
    from pathlib import Path

    from pptx import Presentation
    p = Presentation(str(Path(__file__).resolve().parent / "corp.pptx"))
    ix = index(p)
    print(len(ix), "icons:", ", ".join(names(ix)))
    print(Emu(0))
