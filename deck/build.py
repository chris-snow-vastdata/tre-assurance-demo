"""The deck, on the corporate VAST 2026 template (deck/corp.pptx, not in git), with its own layouts and icons.

    uv run --no-project --with python-pptx python deck/build_corp.py

Writes deck/out/tre-assurance.pptx and the talk track deck/out/scenes-deck.json.
"""
from __future__ import annotations

import copy
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

import icons as iconlib

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"

NAVY, NAVY2, INK = RGBColor(0x08, 0x16, 0x36), RGBColor(0x0F, 0x20, 0x42), RGBColor(0x0E, 0x14, 0x2C)
BLUE, VBLUE, BLUE_DD = RGBColor(0x18, 0xA3, 0xD1), RGBColor(0x1F, 0xD9, 0xFE), RGBColor(0x13, 0x7C, 0xA0)
GREEN, YELLOW, RED = RGBColor(0x06, 0xD6, 0x9F), RGBColor(0xFF, 0xBC, 0x41), RGBColor(0xFF, 0x41, 0x64)
WHITE, MUTED, LINE = RGBColor(0xFF, 0xFF, 0xFF), RGBColor(0x4A, 0x55, 0x68), RGBColor(0xD9, 0xE2, 0xEC)
OUTC = {"SAFE": (GREEN, INK), "CHANGES": (YELLOW, INK), "WITHHOLD": (RED, WHITE)}

prs = Presentation(str(HERE / "corp.pptx"))
TEMPLATE_SLIDES = len(prs.slides)
ICONS = iconlib.index(prs)
L = {l.name: l for l in prs.slide_layouts}


# ---------------------------------------------------------------- helpers

def ph(slide, idx):
    return next((p for p in slide.placeholders if p.placeholder_format.idx == idx), None)


def fill_ph(slide, idx, text, size=None, bold=None, color=None):
    p = ph(slide, idx)
    if p is None:
        return None
    tf = p.text_frame
    paras = text if isinstance(text, list) else [text]
    # keep the placeholder's own paragraph and run formatting: replace text run by run
    first = tf.paragraphs[0]
    for extra in list(tf.paragraphs[1:]):
        extra._p.getparent().remove(extra._p)  # noqa: SLF001
    for r in list(first.runs)[1:]:
        r._r.getparent().remove(r._r)  # noqa: SLF001
    for i, t in enumerate(paras):
        para = first if i == 0 else tf.add_paragraph()
        run = para.runs[0] if para.runs else para.add_run()
        run.text = t
        if size:
            run.font.size = Pt(size)
        if bold is not None:
            run.font.bold = bold
        if color is not None:
            run.font.color.rgb = color
    return p


def drop_ph(slide, idx):
    p = ph(slide, idx)
    if p is not None:
        p._element.getparent().remove(p._element)  # noqa: SLF001


def drop_empty(slide, keep=()):
    """Remove placeholders left empty, so no prompt text ("Click to add…") shows."""
    for p in list(slide.placeholders):
        if p.placeholder_format.idx in keep or p.placeholder_format.type == 13:   # keep slide numbers
            continue
        if not p.has_text_frame or not p.text_frame.text.strip():
            p._element.getparent().remove(p._element)  # noqa: SLF001


def _alpha(fill_el, pct):
    clr = fill_el.find(f".//{A}srgbClr")
    if clr is not None:
        a = etree.SubElement(clr, f"{A}alpha")
        a.set("val", str(int(pct * 1000)))


def shape(slide, x, y, w, h, kind=MSO_SHAPE.ROUNDED_RECTANGLE, fill=WHITE, line=None, alpha=None, radius=0.08,
          lw=0.75, shadow=False, line_alpha=None):
    s = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    if kind == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    st = s._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}style")  # noqa: SLF001
    if st is not None:
        s._element.remove(st)  # noqa: SLF001
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
        if alpha is not None:
            _alpha(s.fill._xPr.find(f"{A}solidFill"), alpha)  # noqa: SLF001
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(lw)
        if line_alpha is not None:
            _alpha(s._element.spPr.find(f"{A}ln"), line_alpha)  # noqa: SLF001
    spPr = s._element.spPr  # noqa: SLF001
    eff = etree.SubElement(spPr, f"{A}effectLst")
    if shadow:
        sh = etree.SubElement(eff, f"{A}outerShdw", blurRad="190500", dist="38100", dir="5400000", algn="t", rotWithShape="0")
        c = etree.SubElement(sh, f"{A}srgbClr", val="0E142C")
        etree.SubElement(c, f"{A}alpha", val="12000")
    return s


def glass(slide, x, y, w, h, radius=0.07):
    """The template's glass card: translucent white over the gradient, a hairline edge, a soft shadow."""
    return shape(slide, x, y, w, h, fill=WHITE, alpha=62, line=WHITE, lw=1.0, radius=radius, shadow=True)


def text(slide, x, y, w, h, content, size=15, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
         spacing=4):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for side in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{side}", 0)
    paras = content if isinstance(content, list) else [content]
    for i, p in enumerate(paras):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = align
        if i:
            para.space_before = Pt(spacing)
        runs = p if isinstance(p, list) else [p]
        for r in runs:
            t, o = (r, {}) if isinstance(r, str) else r
            run = para.add_run()
            run.text = t
            run.font.name = "Arial"
            run.font.size = Pt(o.get("size", size))
            run.font.bold = o.get("bold", bold)
            run.font.color.rgb = o.get("color", color)
    return tb


def icon(slide, name, x, y, d=0.62, bg=NAVY, fg=WHITE):
    """The deck's motif: a template icon in a navy circle."""
    shape(slide, x, y, d, d, kind=MSO_SHAPE.OVAL, fill=bg)
    pad = d * 0.22
    iconlib.place(slide, ICONS, name, x + pad, y + pad, d - 2 * pad, color=fg)


def chip(slide, x, y, code, label=None, w=None, h=0.34, size=11):
    names = {"SAFE": "Safe to release", "CHANGES": "Release after changes", "WITHHOLD": "Withhold"}
    t = label or names[code]
    bg, fg = OUTC[code]
    s = shape(slide, x, y, w or (0.095 * len(t) + 0.36), h, fill=bg, radius=0.5)
    tf = s.text_frame
    for side in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{side}", Inches(0.04))
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = t
    r.font.name, r.font.size, r.font.bold, r.font.color.rgb = "Arial", Pt(size), True, fg
    return s


def arrow(slide, x1, y1, x2, y2, color=BLUE_DD, width=1.5):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()  # noqa: SLF001
    tail = ln.makeelement(f"{A}tailEnd", {"type": "triangle", "w": "med", "len": "med"})
    ln.append(tail)
    return c


TALK = []


def notes(slide, sid, step, t, say=None):
    slide.notes_slide.notes_text_frame.text = t
    TALK.append({"slide": len(prs.slides) - TEMPLATE_SLIDES, "id": sid, "step": step, "text": t, **({"say": say} if say else {})})


def titled(title, subtitle, layout="Title-Subtitle"):
    s = prs.slides.add_slide(L[layout])
    fill_ph(s, 1, title)
    fill_ph(s, 2, subtitle)
    return s


def source(slide, t):
    text(slide, 0.84, 6.5, 10.5, 0.25, t, size=10, color=MUTED)


# ---------------------------------------------------------------- slides

# 1 title
s = prs.slides.add_slide(L["Title Slide"])
fill_ph(s, 0, "TRE assurance")
fill_ph(s, 1, "Assisted output checking, where the data lives, on the VAST AI OS")
glass(s, 4.64, 5.55, 4.05, 0.62, radius=0.5)
text(s, 4.64, 5.55, 4.05, 0.62, "Shown with synthetic data", size=13, color=INK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
notes(s, "s01", "Title", "TRE assurance: assisted output checking, where the data lives. In this session we'll show how the "
      "VAST AI OS can check what researchers want to take out of a trusted research environment, show the evidence, and "
      "leave the decision to a trained output checker. Everything you'll see is synthetic: a fictional TRE, fictional "
      "researchers, and no real patient data.")

# 2 agenda
s = prs.slides.add_slide(L["Agenda_3"])
fill_ph(s, 0, "Agenda")
items = ["Why output checking matters", "Check in place, decide in person", "Live demo: from airlock to release",
         "How it's built, and what VAST enforces", "From demonstrator to deployment"]
for i, (num_idx, txt_idx) in enumerate(((6, 1), (7, 2), (13, 4), (8, 5), (9, 3))):
    n = fill_ph(s, num_idx, f"{i + 1:02d}", size=20, bold=True, color=BLUE)
    n.text_frame.word_wrap = False
    fill_ph(s, txt_idx, items[i])
notes(s, "s02", "Agenda", "We'll start with why output checking matters, then the approach. Then a live demo, how it's built, "
      "what VAST enforces, and what a real deployment would add.",
      say="We'll start with why output checking matters, [pause 0.4] then the approach. [pause 0.4] Then a live demo, "
          "how it's built, [pause 0.3] what VAST enforces, [pause 0.3] and what a real deployment would add.")

# 3 the problem
s = titled("Every output is a possible disclosure", "And output checking is skilled, manual work")
cards = [("calculator", "Small numbers", "A count of 3, or a zero in a small group, can identify a person or reveal "
          "something about them.", YELLOW),
         ("user clinical pathologist", "Identifiers and records", "An NHS number pasted into a table, or one row per "
          "person, is data leaving the TRE, not a result.", RED),
         ("layered", "Hidden in combination", "One contributor dominating a total, or two tables that differ by a few "
          "people, reveal what each alone does not.", BLUE)]
for i, (ic, t, d, c) in enumerate(cards):
    x = 0.84 + i * 3.95
    glass(s, x, 2.1, 3.7, 3.05)
    icon(s, ic, x + 0.3, 2.4)
    text(s, x + 0.3, 3.2, 3.1, 0.4, t, size=20, bold=True, color=INK)
    text(s, x + 0.3, 3.7, 3.1, 1.4, d, size=14, color=MUTED)
shape(s, 0.84, 5.45, 11.6, 0.8, fill=NAVY, radius=0.12)
text(s, 1.14, 5.45, 11.0, 0.8, [[("Every output is checked before it leaves. ", {"bold": True, "color": WHITE}),
                                 ("As TREs grow, that check becomes the airlock's bottleneck.", {"color": VBLUE})]],
     size=16, anchor=MSO_ANCHOR.MIDDLE)
notes(s, "s03", "The problem", "Every output that leaves a trusted research environment is a possible disclosure. A small "
      "count can identify someone. An identifier pasted into a table, or one row per person, is data leaving, not a result. "
      "And two harmless-looking outputs can reveal something together. So every output is checked by a trained person "
      "before it leaves, and as TREs grow, that check becomes the bottleneck.")

# 4 five safes
s = titled("The Five Safes, and where this fits", "A framework TREs use to manage access to sensitive data")
safes = [("users group", "Safe people", False), ("white paper", "Safe projects", False), ("data protection", "Safe settings", False),
         ("table database", "Safe data", True), ("checkmark", "Safe outputs", True)]
for i, (ic, t, hot) in enumerate(safes):
    x = 0.84 + i * 2.35
    if hot:
        shape(s, x, 2.1, 2.15, 2.1, fill=NAVY, radius=0.1)
    else:
        glass(s, x, 2.1, 2.15, 2.1)
    icon(s, ic, x + 0.75, 2.38, d=0.62, bg=BLUE if hot else NAVY)
    text(s, x + 0.1, 3.2, 1.95, 0.4, t, size=16, bold=True, color=WHITE if hot else INK, align=PP_ALIGN.CENTER)
    text(s, x + 0.1, 3.6, 1.95, 0.5, "this demo" if hot else "the TRE's own controls", size=12, align=PP_ALIGN.CENTER,
         color=VBLUE if hot else MUTED)
glass(s, 0.84, 4.5, 11.6, 1.65)
text(s, 1.14, 4.62, 11.0, 1.45, [[("Safe outputs ", {"bold": True, "color": INK}),
     ("is the step where residual disclosure risk is managed: statistical disclosure control on everything that leaves. "
      "This demo assists that step, and the checks on data in the airlock. Accreditation, researcher training and the "
      "environment itself stay with the TRE.", {})]], size=15, color=MUTED, anchor=MSO_ANCHOR.MIDDLE)
source(s, "The Five Safes framework was first used to describe the ONS Virtual Microdata Laboratory; SATRE, the standard "
          "architecture for TREs, builds on it.")
notes(s, "s04", "Five Safes", "Most TREs manage risk with the Five Safes: safe people, projects, settings, data and outputs. "
      "This demo is about the last two: what's in the airlock, and what leaves it. Safe outputs is where disclosure control "
      "happens. Accreditation, researcher training and the environment itself stay with the TRE.")

# 5 what checkers look for
s = titled("What output checkers look for", "The rules in this demo, loosely following common practice")
rules = [("calculator", "Small cells", "Counts below a threshold, often 10, are suppressed or merged."),
         ("user clinical pathologist", "Direct identifiers", "NHS numbers, postcodes and dates of birth never leave."),
         ("table database", "Record-level data", "One row per person stays inside; aggregates leave."),
         ("graph growth", "Dominance", "One contributor making up most of a total reveals its value."),
         ("layered", "Differencing", "Two outputs that differ by a few people reveal the people between them."),
         ("function", "Model outputs", "Residuals, or too few degrees of freedom, expose individuals.")]
for i, (ic, t, d) in enumerate(rules):
    x, y = 0.84 + (i % 3) * 3.92, 2.1 + (i // 3) * 2.1
    glass(s, x, y, 3.68, 1.9)
    icon(s, ic, x + 0.25, y + 0.28, d=0.56)
    text(s, x + 0.98, y + 0.36, 2.6, 0.4, t, size=17, bold=True)
    text(s, x + 0.25, y + 0.98, 3.2, 0.9, d, size=13, color=MUTED)
notes(s, "s05", "What checkers look for", "Output checkers look for six things. Small cells, usually counts below ten. "
      "Direct identifiers. Record-level data. Dominance, where one contributor makes up most of a total. Differencing, "
      "where two outputs together reveal a small group. And model outputs that expose individuals, such as residuals.")

# 6 the approach
s = titled("Check in place. Decide in person.", "The rules propose; an output checker decides")
pr = [("data vault", "In the airlock", "Outputs are checked where the researcher wrote them. Nothing leaves until released."),
      ("magnifying glass", "Evidence first", "Every finding points at the cell, column or line it came from."),
      ("brain", "Guarded model", "A model can add a concern, never clear one, and only on an approved endpoint."),
      ("users", "Two-person rule", "An output checker releases what is safe; an exception needs a second checker."),
      ("link", "Bound to the bytes", "A release is signed over the file's hash; any change takes it back."),
      ("data protection", "Enforced by VAST", "Only released outputs of their own project leave, for each researcher.")]
for i, (ic, t, d) in enumerate(pr):
    x, y = 0.84 + (i % 3) * 3.92, 2.1 + (i // 3) * 2.1
    glass(s, x, y, 3.68, 1.9)
    icon(s, ic, x + 0.25, y + 0.28, d=0.56)
    text(s, x + 0.98, y + 0.36, 2.55, 0.4, t, size=17, bold=True)
    text(s, x + 0.25, y + 0.98, 3.2, 0.9, d, size=13, color=MUTED)
notes(s, "s06", "The approach", "So the approach is: check in place, and decide in person. Outputs are checked where the "
      "researcher wrote them, and nothing leaves until it's released. Every finding points at its evidence. A model can "
      "add a concern but never clear one. An output checker releases what's safe, and an exception needs a second checker. "
      "The release is signed over the file's bytes, and VAST enforces who can take it out.")

# 7 seven steps
s = titled("Seven steps, from an output request to a release", "Nothing leaves until step 6")
steps = [("magnifying glass", "Discover", "An event, or the airlock sweep"), ("document", "Extract", "Tables, text and declarations"),
         ("list", "Check", "Rules with evidence"), ("checkmark", "Validate", "Any model proposal"),
         ("users", "Decide", "Output checker, and a second for exceptions"), ("link", "Release", "Signed over the file's hash"),
         ("again", "Recheck", "When the file or the rules change")]
for i, (ic, t, d) in enumerate(steps):
    cx = 0.84 + i * 1.69 + 0.75
    hot = i == 4
    icon(s, ic, cx - 0.4, 2.35, d=0.8, bg=BLUE if hot else NAVY)
    text(s, cx - 0.8, 3.3, 1.6, 0.35, f"{i + 1}  {t}", size=15, bold=True, align=PP_ALIGN.CENTER, color=BLUE_DD if hot else INK)
    text(s, cx - 0.78, 3.68, 1.56, 0.8, d, size=12, color=MUTED, align=PP_ALIGN.CENTER)
    if i < 6:
        arrow(s, cx + 0.48, 2.75, cx + 1.21, 2.75)
glass(s, 0.84, 4.95, 11.6, 1.25)
text(s, 1.14, 4.95, 11.0, 1.25, [[("Until an output checker releases it, it stays in the airlock. ", {"bold": True, "color": INK}),
     ("A researcher's own assessment is a claim to check, and every step, refusals included, goes to the audit trail.", {})]],
     size=15, color=MUTED, anchor=MSO_ANCHOR.MIDDLE)
notes(s, "s07", "Seven steps", "There are seven steps. Discover the request, extract its tables and text, check it against the "
      "rules, validate any model proposal, then an output checker decides, the release is signed, and it's rechecked if the "
      "file or the rules change. Until it's released, it stays in the airlock.",
      say="There are seven steps. Discover the request, extract its tables and text, check it against the rules, validate any "
          "model proposal, then an output checker decides, [pause 0.3] the release is signed, [pause 0.3] and it's rechecked "
          "if the file or the rules change. Until it's released, it stays in the airlock.")

# 8 the synthetic TRE
s = titled("The TRE in the demo", "Northvale TRE: fictional, and every output synthetic")
facts = [("document", "13", "output requests", "tables, a model, a figure, notes"), ("list", "6", "rules", "a fictional policy, versions 1.0 and 1.1"),
         ("life sciences", "2", "projects", "cardiometabolic and respiratory research"), ("users", "6", "people", "researchers, two checkers, a custodian")]
for i, (ic, n, t, d) in enumerate(facts):
    x = 0.84 + i * 2.95
    glass(s, x, 2.1, 2.75, 2.3)
    icon(s, ic, x + 1.9, 2.3, d=0.56)
    text(s, x + 0.25, 2.25, 1.6, 0.9, n, size=44, bold=True, color=NAVY)
    text(s, x + 0.25, 3.2, 2.3, 0.35, t, size=16, bold=True)
    text(s, x + 0.25, 3.58, 2.3, 0.8, d, size=12.5, color=MUTED)
shape(s, 0.84, 4.65, 11.6, 0.95, fill=NAVY, radius=0.1)
text(s, 1.14, 4.65, 11.0, 0.95, [[("The cases  ", {"bold": True, "color": VBLUE}),
     ("a safe table · small cells · zeros · a figure · model coefficients · per-person residuals · a dominated total · "
      "a differencing pair · direct identifiers · a methods note · a prompt-injection attempt · a duplicate", {"color": WHITE})]],
     size=14, anchor=MSO_ANCHOR.MIDDLE)
text(s, 0.84, 5.75, 11.6, 0.7, [[("The data is synthetic; the VAST cluster is real.  ", {"bold": True, "color": NAVY}),
     ("Every trigger, function, record and refusal in the demo happens live on it. "
      "The TRE, its people and rules are invented, no real patient data is used, and the rules are not any real TRE's policy.",
      {"color": MUTED})]], size=12)
notes(s, "s08", "The TRE", "The demo uses a fictional TRE, Northvale: thirteen synthetic output requests from two research "
      "projects, six output-checking rules in two versions, and six people: researchers, two output checkers and a data "
      "custodian. The data is synthetic, but the VAST cluster is real: every trigger, function, record and refusal "
      "you'll see happens live on it. Each request is one case output checkers meet, from a safe table to an attempt to trick the model.")


def divider(title, sub):
    s = prs.slides.add_slide(L["Divider-Graphic_1"])
    fill_ph(s, 0, title)
    fill_ph(s, 3, "UP NEXT")
    fill_ph(s, 4, sub)
    drop_empty(s)
    return s


s = divider("Live demo", "From airlock to release")
notes(s, "s09", "Live demo", "Let's see it working.")
s = divider("How it's built", "On the VAST AI OS")
notes(s, "s10", "How it's built", "So how is it built?")

# 11 architecture
s = prs.slides.add_slide(L["Content+Graphic - Dark"])
fill_ph(s, 1, "On the VAST AI OS", size=26)
fill_ph(s, 2, "Every component runs inside the TRE")
fill_ph(s, 3, ["Researchers write outputs to the airlock view.", "An element trigger sends each write through the Event Broker "
               "to a DataEngine function that checks it.", "Results go to VAST DataBase; VAST Catalog finds what nobody checked.",
               "Object tags and identity policies let VAST decide what leaves."])
comps = [("datalake", "VAST DataStore", "the airlock view, S3 and NFS", 5.35, 1.35), ("sync engine", "VAST Event Broker", "element trigger events", 7.9, 1.35),
         ("function", "VAST DataEngine", "the check function", 10.45, 1.35), ("table database", "VAST DataBase", "checks, decisions, audit", 10.45, 3.65),
         ("data catalog", "VAST Catalog", "finds what nobody checked", 7.9, 3.65), ("data protection", "Identity policies", "tags decide what leaves", 5.35, 3.65)]
for ic, t, d, x, y in comps:
    shape(s, x, y, 2.2, 1.75, fill=WHITE, alpha=9, line=WHITE, line_alpha=35, radius=0.08)
    iconlib.place(s, ICONS, ic, x + 0.875, y + 0.22, 0.45, color=VBLUE)
    text(s, x + 0.08, y + 0.8, 2.04, 0.35, t, size=14, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    text(s, x + 0.08, y + 1.15, 2.04, 0.5, d, size=11.5, color=RGBColor(0xB8, 0xC4, 0xD6), align=PP_ALIGN.CENTER)
for x1, y1, x2, y2 in ((7.58, 2.22, 7.87, 2.22), (10.13, 2.22, 10.42, 2.22), (11.55, 3.13, 11.55, 3.62), (10.42, 4.52, 10.13, 4.52), (7.87, 4.52, 7.58, 4.52)):
    arrow(s, x1, y1, x2, y2, color=VBLUE)
shape(s, 5.35, 5.75, 7.3, 0.62, fill=WHITE, alpha=9, line=WHITE, line_alpha=35, radius=0.3)
iconlib.place(s, ICONS, "brain", 5.6, 5.85, 0.42, color=VBLUE)
text(s, 6.2, 5.75, 6.3, 0.62, [[("Model  ", {"bold": True, "color": WHITE}), ("optional, on an approved endpoint inside the TRE", {"color": RGBColor(0xB8, 0xC4, 0xD6)})]],
     size=13, anchor=MSO_ANCHOR.MIDDLE)
t11 = ("Everything runs on one VAST cluster, in one tenant inside the TRE. Researchers write outputs to the airlock, a VAST "
       "DataStore view. An element trigger sends each write through the VAST Event Broker to a VAST DataEngine function, which "
       "checks it and records the result in VAST DataBase. VAST Catalog finds outputs nobody has checked. And when an output is "
       "released, object tags and identity policies let VAST itself decide who can take it out.")
notes(s, "s11", "Architecture", t11, say=t11.replace("DataStore", "Data Store").replace("DataEngine", "Data Engine").replace("DataBase", "Data Base"))

# 12 guard rails
s = titled("The model is a witness, not a judge", "What it proposes is checked before anything uses it")
rails = [("lock box", "Approved endpoint only", "No model call leaves the TRE; the endpoint must be on an allowlist."),
         ("hacker", "Data is never instructions", "Text in an output that addresses the model is flagged and changes nothing."),
         ("magnifying glass", "Every quote is checked", "Each piece of evidence must appear word for word where the model says."),
         ("list", "Rules must exist", "Only rules in this version count, and the outcome must follow from them."),
         ("alert", "Add concerns, never clear them", "A model can raise a concern; it can never release what the rules flagged."),
         ("document", "Rejected, and recorded", "A proposal that fails is kept in the audit trail; the rules' result stands.")]
for i, (ic, t, d) in enumerate(rails):
    x, y = 0.84 + (i % 2) * 5.9, 2.1 + (i // 2) * 1.42
    glass(s, x, y, 5.6, 1.25)
    icon(s, ic, x + 0.28, y + 0.32, d=0.6)
    text(s, x + 1.1, y + 0.2, 4.3, 0.4, t, size=17, bold=True)
    text(s, x + 1.1, y + 0.6, 4.3, 0.6, d, size=13, color=MUTED)
notes(s, "s12", "Guard rails", "The model is a witness, not a judge. It only runs on an approved endpoint inside the TRE. Text "
      "in an output that speaks to the model is flagged and changes nothing. Every quote it gives is checked, every rule must "
      "exist in this version, and it can add a concern but never clear one. Anything it gets wrong is recorded and ignored.")

# 13 roles
s = titled("Authority, and the two-person rule", "Who may decide, and on what")
rows = [("user biochemist", "Researcher", "Decides nothing about outputs, their own included; sees only their projects"),
        ("checkmark", "Output checker", "Releases what the rules found safe; withholds anything, with feedback"),
        ("users", "Second checker", "Confirms an exception another checker released: the two-person rule"),
        ("shield", "Data custodian", "Issues the rules; may release an exception alone, with an authority reference")]
for i, (ic, r, d) in enumerate(rows):
    y = 2.1 + i * 0.98
    glass(s, 0.84, y, 7.0, 0.82)
    icon(s, ic, 1.0, y + 0.13, d=0.56)
    text(s, 1.75, y, 1.9, 0.82, r, size=16, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 3.65, y, 4.05, 0.82, d, size=13, color=MUTED, anchor=MSO_ANCHOR.MIDDLE)
shape(s, 8.1, 2.1, 4.34, 3.75, fill=NAVY, radius=0.08)
iconlib.place(s, ICONS, "link", 8.4, 2.38, 0.5, color=VBLUE)
text(s, 8.4, 3.05, 3.8, 2.7, [[("Every decision names", {"bold": True, "size": 17, "color": WHITE})], "the check it was made on",
                              "the output's sha256", "the rules version",
                              [("If any has changed since, the decision is refused.", {"bold": True, "color": VBLUE})]],
     size=14, color=WHITE, spacing=8)
text(s, 0.84, 6.12, 11.6, 0.35, "Every attempt goes to the audit trail, refusals included: who, what, under which rules, and why.",
     size=14, color=MUTED)
notes(s, "s13", "Authority", "Decisions follow roles. Researchers decide nothing about outputs, their own included. An output "
      "checker releases what the rules found safe, and can withhold anything with feedback. Releasing an exception needs a "
      "second output checker, the two-person rule. Every decision names the check, the file's hash and the rules version, "
      "and is refused if any has changed.")

# 14 release bound to bytes
s = titled("A release bound to the bytes it describes", "Illustrative format; the TRE's own release records in a deployment")
glass(s, 0.84, 2.1, 5.6, 3.6)
icon(s, "checkmark", 1.14, 2.35, bg=RGBColor(0x05, 0x8F, 0x6B))
text(s, 1.95, 2.45, 4.3, 0.45, "What a release emits", size=18, bold=True)
text(s, 1.14, 3.25, 5.0, 2.4, ["A release record: project, request, the rules, who released it, and why for an exception.",
                               "A binding: the file's sha256, the record's hash and the decision, signed with Ed25519.",
                               "Object tags on VAST: released, and the project it belongs to."], size=14, color=MUTED, spacing=10)
glass(s, 6.84, 2.1, 5.6, 3.6)
icon(s, "alert", 7.14, 2.35, bg=RGBColor(0xC8, 0x2A, 0x45))
text(s, 7.95, 2.45, 4.3, 0.45, "The release no longer holds when", size=18, bold=True)
text(s, 7.14, 3.25, 5.0, 2.4, ["the file has changed since it was released", "the release record has been edited",
                               "the binding names another file", "it was signed with a key the TRE doesn't trust",
                               [("A changed file loses its release and tags, and goes back to the airlock.", {"bold": True, "color": INK})]],
     size=14, color=MUTED, spacing=8)
notes(s, "s14", "Release", "A release emits a record and a binding: the file's hash, the record's hash and the decision, signed. "
      "On VAST it also sets the object's tags. If the file changes, the record is edited, or the binding names another file, "
      "the release no longer holds, and the output goes back to the airlock.")

# 15 enforced vs simulated
s = titled("What VAST enforces, and what the demo simulates", "So nobody mistakes one for the other")
rows = [("data protection", "Taking an output out", "Enforced by VAST", GREEN, INK, "Each researcher's VAST identity can read an "
         "output only when it is tagged released for one of their projects; unreleased outputs match nothing."),
        ("magnifying glass", "Queue and visibility", "Filtered by the portal", BLUE, WHITE, "Researchers see only their projects' requests."),
        ("checkmark", "Decisions", "Checked by the service", BLUE, WHITE, "Roles, the two-person rule and versions are checked, and recorded in VAST DataBase."),
        ("user", "Sign-in", "Simulated", YELLOW, INK, "The demo lets you choose who you are; a TRE uses its own identity provider.")]
for i, (ic, a, b, bg, fg, c) in enumerate(rows):
    y = 2.1 + i * 1.05
    glass(s, 0.84, y, 11.6, 0.9)
    icon(s, ic, 1.02, y + 0.15, d=0.6)
    text(s, 1.85, y, 2.4, 0.9, a, size=16, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    shape(s, 4.3, y + 0.24, 2.3, 0.42, fill=bg, radius=0.5)
    text(s, 4.3, y + 0.24, 2.3, 0.42, b, size=12.5, bold=True, color=fg, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 6.85, y, 5.4, 0.9, c, size=13, color=MUTED, anchor=MSO_ANCHOR.MIDDLE)
notes(s, "s15", "Enforced and simulated", "It's important to be clear about what is enforced. Taking an output out is enforced by "
      "VAST: each researcher's identity can read an output only when it's tagged released for one of their projects. The queue "
      "is filtered by the portal, decisions are checked by the service, and the sign-in is simulated for the demo.")

# 16 measured
s = titled("Measured before anyone checks", "On the synthetic airlock, against expected outcomes the checks never see")
nums = [("13/13", "as expected, with the rules alone", NAVY), ("0", "too permissive: nothing released that should be held", RGBColor(0x05, 0x8F, 0x6B)),
        ("0", "too cautious", RGBColor(0x05, 0x8F, 0x6B)), ("1", "figure sent for a manual check, as it should be", BLUE_DD)]
for i, (n, d, c) in enumerate(nums):
    x = 0.84 + i * 2.95
    glass(s, x, 2.1, 2.75, 2.25)
    text(s, x + 0.25, 2.3, 2.3, 1.0, n, size=48, bold=True, color=c)
    text(s, x + 0.25, 3.35, 2.3, 0.95, d, size=14, color=MUTED)
shape(s, 0.84, 4.6, 11.6, 0.9, fill=NAVY, radius=0.1)
text(s, 1.14, 4.6, 11.0, 0.9, [[("Every key finding found  ", {"bold": True, "color": VBLUE}),
     ("small cells, identifiers, record-level data, dominance, differencing, residuals, prompt injection", {"color": WHITE})]],
     size=15, anchor=MSO_ANCHOR.MIDDLE)
text(s, 0.84, 5.75, 11.6, 0.6, "The corpus exercises each case once: it checks behaviour, not accuracy on real outputs. Releasing "
     "what should be held is reported apart from holding what was safe, because it is the dangerous one.", size=12.5, color=MUTED)
notes(s, "s16", "Measured", "We measure the recommendations before anyone checks them. With the rules alone, all thirteen get "
      "the expected outcome, nothing is too permissive, and the one figure goes to a person, as it should. Every key finding is "
      "found. The corpus checks behaviour, one case each, not accuracy on real outputs.")

# 17 deployment
s = titled("From demonstrator to deployment", "What a TRE deployment adds")
adds = [("white paper", "Your rules", "Your TRE's thresholds and output-checking policy, in place of the fictional ones."),
        ("sync engine", "Your request workflow", "The checks run inside your existing output request process."),
        ("users", "Your identity", "Sign-in through your identity provider, with roles from your records."),
        ("shield", "Accredited setting", "Inside your accredited environment, with models on approved endpoints."),
        ("table database", "Ingress too", "Checks on data arriving: identifiers found and held before anyone uses it."),
        ("interconnected dataspace", "Federated TREs", "Sites exchanging only approved outputs and metadata.")]
for i, (ic, t, d) in enumerate(adds):
    x, y = 0.84 + (i % 3) * 3.92, 2.1 + (i // 3) * 2.1
    glass(s, x, y, 3.68, 1.9)
    icon(s, ic, x + 0.25, y + 0.28, d=0.56)
    text(s, x + 0.98, y + 0.36, 2.6, 0.4, t, size=16, bold=True)
    text(s, x + 0.25, y + 0.98, 3.2, 0.9, d, size=13, color=MUTED)
notes(s, "s17", "Deployment", "Taking this to a deployment means your own rules and thresholds, the checks running inside your "
      "existing request workflow, your identity provider, your accredited environment, checks on data arriving as well as "
      "leaving, and later, federated TREs exchanging only approved outputs.")

# 18 close
s = prs.slides.add_slide(L["Divider Slide -Statments"])
fill_ph(s, 0, "Check in place. Decide in person. Release on the platform.")
text(s, 1.08, 4.85, 11.17, 0.5, "Thank you", size=22, bold=True, color=BLUE_DD, align=PP_ALIGN.CENTER)
notes(s, "s18", "Close", "Check in place, decide in person, release on the platform. Thank you.")

# ---------------------------------------------------------------- drop the template's own slides
ids = prs.slides._sldIdLst  # noqa: SLF001
for sld in list(ids)[:TEMPLATE_SLIDES]:
    prs.part.drop_rel(sld.rId)
    ids.remove(sld)
for sl in prs.slides:
    drop_empty(sl)

OUT.mkdir(exist_ok=True)
prs.save(str(OUT / "tre-assurance.pptx"))
for t in TALK:
    t["part"] = "part1" if t["slide"] <= 9 else "part2"
import json  # noqa: E402
(OUT / "scenes-deck.json").write_text(json.dumps(TALK, indent=1, ensure_ascii=False) + "\n")
print(f"{len(prs.slides)} slides -> {OUT / 'tre-assurance.pptx'}")
