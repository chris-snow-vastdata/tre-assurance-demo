"""The blog post, as a Word file: blog/out/tre-assurance-blog.docx.

    uv run --no-project --with python-docx python blog/build_blog.py

Screenshots come from the demo recording's stills (video/demo/qc/NN-tNN.png).
"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
QC = ROOT / "video" / "demo" / "qc"
OUT = ROOT / "blog" / "out"
NAVY, BLUE, MUTED = RGBColor(0x08, 0x16, 0x36), RGBColor(0x13, 0x7C, 0xA0), RGBColor(0x56, 0x61, 0x75)

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
for side in ("left_margin", "right_margin"):
    setattr(sec, side, Cm(2.3))
sec.top_margin = sec.bottom_margin = Cm(2.2)

st = doc.styles
st["Normal"].font.name = "Arial"
st["Normal"].element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")
st["Normal"].font.size = Pt(11)
st["Normal"].paragraph_format.space_after = Pt(8)
st["Normal"].paragraph_format.line_spacing = 1.2
for name, size, color in (("Title", 26, NAVY), ("Heading 1", 16, NAVY), ("Heading 2", 13, BLUE)):
    s = st[name]
    s.font.name, s.font.size, s.font.bold, s.font.color.rgb = "Arial", Pt(size), True, color
    s.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")
    s.paragraph_format.space_before = Pt(18 if name != "Title" else 0)
    s.paragraph_format.space_after = Pt(8)
    s.paragraph_format.keep_with_next = True


def p(text, bold_lead=None, italic=False, color=None, size=None, after=None):
    para = doc.add_paragraph()
    if bold_lead:
        r = para.add_run(bold_lead)
        r.bold = True
    r = para.add_run(text)
    r.italic = italic
    if color:
        r.font.color.rgb = color
    if size:
        r.font.size = Pt(size)
    if after is not None:
        para.paragraph_format.space_after = Pt(after)
    return para


def bullets(items):
    for it in items:
        para = doc.add_paragraph(style="List Bullet")
        if isinstance(it, tuple):
            para.add_run(it[0]).bold = True
            para.add_run(it[1])
        else:
            para.add_run(it)
        para.paragraph_format.space_after = Pt(4)


def figure(name, caption):
    img = QC / name
    if not img.exists():
        p(f"[Figure: {caption}]", italic=True, color=MUTED)
        return
    doc.add_picture(str(img), width=Cm(16.4))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    c = p(caption, italic=True, color=MUTED, size=9.5, after=14)
    c.alignment = WD_ALIGN_PARAGRAPH.CENTER



doc.add_paragraph("TRE Assurance: Assisted Output Checking Where the Data Lives", style="Title")
p("Authored by", color=MUTED, size=9.5, after=0)
p("Chris Snow, Senior Systems Engineer", size=10.5, after=14)

doc.add_heading("Every Output Is a Possible Disclosure", level=1)
p("Trusted research environments let approved researchers analyse sensitive data, such as health records, without the data "
  "ever leaving. What does leave are the results: tables, model summaries and figures. Each one is a possible disclosure. "
  "A count of three can identify someone. An identifier pasted into a table, or one row per person, is data leaving rather "
  "than a result. And two outputs that are each harmless can reveal something together.")
p("So every output is checked by a trained output checker before it leaves. Most TREs manage risk with the Five Safes "
  "framework, and output checking is its safe outputs step: statistical disclosure control on everything that goes out. It "
  "is skilled, manual work, and as TREs grow and more researchers use them, it becomes the airlock's bottleneck.")

doc.add_heading("Check in Place, Decide in Person", level=1)
p("We built a working demonstration of assisted output checking on the VAST AI OS. When a researcher asks to take an output "
  "out, the platform checks it where it was written, against the TRE's output-checking rules, and shows the evidence for each "
  "finding. A trained output checker decides. Only then is the release signed and bound to the exact bytes it describes, and "
  "VAST lets the output out only to the researchers on that project.")
p("Everything in the demonstration is synthetic: a fictional TRE, Northvale, with two research projects, three researchers, "
  "two output checkers and a data custodian, six output-checking rules in two versions, and thirteen output requests. Each "
  "request is one case output checkers meet: a safe table, small cells, a zero, a figure, model coefficients, per-person "
  "residuals, a dominated total, a pair of tables that differ by a few people, direct identifiers, a methods note, a "
  "prompt-injection attempt and a duplicate. No real patient data is used, and the rules are not any real TRE's policy.")
p("The data is synthetic; the VAST cluster is real. Every trigger, function, record and refusal in the demonstration "
  "happens live on it.")
figure("02-t02.png", "The output checker's overview after the airlock sweep: thirteen requests checked in place, with their findings.")

doc.add_heading("What the Rules Look For", level=1)
p("The demonstration's rules loosely follow common statistical disclosure control practice:")
bullets([("Small cells. ", "Counts below a threshold of ten are suppressed or merged; version 1.1 counts zeros too."),
         ("Direct identifiers. ", "NHS numbers, postcodes and dates of birth never leave."),
         ("Record-level data. ", "One row per person stays inside; aggregates leave."),
         ("Dominance. ", "A total that one contributor makes up most of reveals that contributor's value."),
         ("Differencing. ", "Two outputs from the same project whose totals differ by a few people reveal those people."),
         ("Model outputs. ", "Residuals, or too few degrees of freedom, expose individuals.")])
p("Every finding points at the cell, column or line it came from, with the advice the researcher needs to fix it. A "
  "researcher's own declaration that an output is safe is treated as a claim to check, and the checker sees when the two disagree.")
figure("05-t05.png", "Small cells of 7 and 3, each highlighted in its row, with the advice to suppress or merge them.")

doc.add_heading("How It Works on the VAST AI OS", level=1)
p("Every component runs on one VAST cluster, in one tenant inside the TRE:")
bullets([("VAST DataStore. ", "Researchers write outputs to the airlock, a view that serves S3 and NFS."),
         ("VAST Event Broker. ", "An element trigger publishes each write as an event."),
         ("VAST DataEngine. ", "A function checks each output as its event arrives and records the result."),
         ("VAST DataBase. ", "Checks, decisions and the audit trail are kept as versioned records."),
         ("VAST Catalog. ", "Finds output requests nobody has checked yet."),
         ("Identity policies and object tags. ", "A release tags the output; each researcher's identity policy allows a read "
          "only for released outputs of their own projects, so VAST itself refuses everything else.")])

doc.add_heading("The Output Checker Decides", level=1)
p("Researchers decide nothing about outputs, their own included. An output checker can release an output the rules found safe, "
  "or withhold any output with feedback for the researcher. Releasing an output the rules flagged is an exception: it needs a "
  "reason, and a second output checker has to confirm it, so no single person can let a flagged output out. The data custodian "
  "issues the rules and can release an exception alone, with an authority reference.")
p("Every decision names the check it was made on, the file's SHA-256 and the rules version, and is refused if any of them has "
  "changed. If a released file changes, its release no longer holds and it goes back to the airlock. When the custodian issues "
  "a new version of the rules, only the outputs it affects go back for checking.")
figure("12-t12.png", "An exception released under the two-person rule: the second output checker confirms it, and the release "
                     "carries both names.")

doc.add_heading("A Guarded Model", level=1)
p("The rules run first and need no model. A model, when one is configured on an approved endpoint inside the TRE, can add a "
  "concern, but only with evidence that appears word for word in the output and a rule that exists in the current version. It "
  "can never clear what the rules flagged. Text in an output that addresses the model, such as an instruction to approve it, is "
  "flagged and changes nothing.")

doc.add_heading("What VAST Enforces, and What the Demo Simulates", level=1)
p("Taking an output out is enforced by VAST. Each researcher in the demonstration has their own VAST identity, and we checked "
  "directly, with each researcher's own S3 key and bypassing the portal, that VAST allows a released output out to its project's "
  "researcher, and refuses an unreleased output and another project's researcher. The queue and visibility are filtered by the "
  "portal, decisions are checked by the service and recorded in VAST DataBase, and sign-in is simulated so the demonstration can "
  "switch between people.")
figure("08-t08.png", "The researcher takes the released table out with their own VAST identity, and VAST allows it.")

doc.add_heading("Measured, Not Claimed", level=1)
p("We measure the recommendations before anyone checks them, against expected outcomes the checks never see. With the rules "
  "alone, all thirteen outputs get the expected recommendation, nothing is too permissive and nothing too cautious, and the one "
  "figure goes to a person for a manual check, as it should. The corpus exercises each case once: it checks behaviour, not "
  "accuracy on real outputs.")

doc.add_heading("From Demonstrator to Deployment", level=1)
p("Taking this to a deployment means:")
bullets(["your TRE's own rules, thresholds and output-checking policy;",
         "the checks running inside your existing output request workflow;",
         "sign-in through your identity provider, with roles from your records;",
         "your accredited environment, with any model on an approved endpoint;",
         "checks on data arriving as well as leaving: identifiers found and held before anyone uses them;",
         "later, federated TREs exchanging only approved outputs and metadata."])
p("The pattern stays the same: check in place, decide in person, and release on the platform.")

doc.add_heading("See It", level=1)
bullets([("Watch the walkthrough: ", "a ten-minute recording of the approach and the live demonstration on VAST."),
         ("See it with your rules: ", "we can run the demonstration with your thresholds and a sample of your outputs."),
         ("Talk to us: ", "contact your VAST account team.")])
p("All data, people, projects and rules in the demonstration are fictional, and no real patient data is used. The "
  "demonstrator is not an accredited TRE component.", italic=True, color=MUTED, size=9.5)

OUT.mkdir(parents=True, exist_ok=True)
out = OUT / "tre-assurance-blog.docx"
doc.save(str(out))
print(out)
