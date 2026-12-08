"""Corrections to the main text of a Word paper, as tracked changes.

The main-text checks used to be reported only; nothing was written into the
Word file (one test paper: "[8][9]", "14 T", "1.9 K" all left as they were).  This
module turns each mechanical rule into a span fix on one paragraph:

==================  =====================================================  =======
Check               Fix                                                    Tier
==================  =====================================================  =======
WORD-UNIT-01        ordinary space before a unit -> non-breaking space    auto
TXT-CITE-01         "[8][9]", "[1], [2]" -> "[8, 9]", "[1, 2]"            auto
TXT-TAB-01          "Tab. 1" -> "Table 1"                                 auto
TXT-FIG-01          "Fig. 1" starting a sentence -> "Figure 1"            auto
BODY-FIG-01         "Figure 1" within a sentence -> "Fig. 1"              suggest
BODY-TYPO-01        "the the" -> "the"                                    suggest
BODY-TYPO-02        "chaos.The" -> "chaos. The"                           suggest
SPELL-01            a misspelling the local model is sure of              suggest
WORD-UNIT-02        "Gev" -> "GeV" (unambiguous symbols only)             suggest
TXT-EQ-01           "equation 1" / "Eq. 1" -> "Eq. (1)"                   suggest
WORD-TITLE-01, FMT-TITLE-02  title in capitals; no closing punctuation             suggest
WORD-AUTH-02        no "and" in the author list                           suggest
WORD-HEAD-01        numbered section heading -> unnumbered                suggest
WORD-HEAD-02        subsection heading in Title Case                      suggest
WORD-CAP-01         "Figure 1 -" / "Fig. 1." -> "Figure 1:"               suggest
WORD-CAP-02         figure caption ends with a full stop                  suggest
WORD-CAP-03         heading-style table caption has no full stop          suggest
WORD-CAP-04         table caption in Title Case (a heading)               suggest
FMT-AFF-01          no ZIP code in a US affiliation address               suggest
==================  =====================================================  =======

Report-only (no safe automatic fix): WORD-STYLE-01 (body text in a heading
style), TXT-ACR-01 (acronyms not expanded at first use), FLOAT-REF-01 (a figure
or table the text never refers to; for the author).

Paragraphs are read through :mod:`src.parser.docx_text`, and the tracked-change
writer changes only the words a fix names, so a paragraph holding a link, an
equation or a field is corrected like any other. What a fix may not touch is
the equation, picture or field itself (``ParagraphText.editable``); such a fix
is left out and its problem stays reported.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from src.autofix.latex_edits import (
    _ALL_UNIT_KEYS,
    _AMBIGUOUS_UNIT_KEYS,
    _COUNTER_WORD_RE,
    _UNIT_BY_LOWER,
)
from src.models import Finding, Severity
from src.parser.docx_text import OBJECT, ParagraphText, body_paragraphs, read_paragraph
from src.parser.word_parser import is_references_heading

NBSP = "\u00a0"


@dataclass
class BodyFix:
    paragraph_index: int
    start: int
    end: int
    before: str
    after: str
    tier: str            # "auto" | "suggest"
    check_id: str
    message: str


@dataclass
class _Para:
    index: int
    text: str            # the paragraph's text (src.parser.docx_text)
    style: str
    model: ParagraphText

    def editable(self, fix: BodyFix) -> bool:
        return self.model.editable(fix.start, fix.end)


def _paragraphs(doc_path: Path) -> list[_Para]:
    import docx

    out = []
    for i, p in enumerate(body_paragraphs(docx.Document(str(doc_path)))):
        model = read_paragraph(p._p)
        out.append(_Para(i, model.text, (p.style.name if p.style is not None else "") or "",
                         model))
    return out


# ---------------------------------------------------------------------------
# Individual rules
# ---------------------------------------------------------------------------

_NUMBER_UNIT_RE = re.compile(
    r"(?<![\w.])(?P<number>\d+(?:[.,]\d+)?)(?P<sep>[ \t]+)(?P<unit>[A-Za-zµΩ]+(?:/[A-Za-z]+)?)(?![A-Za-z])")


def _unit_fixes(p: _Para) -> list[BodyFix]:
    fixes = []
    for m in _NUMBER_UNIT_RE.finditer(p.text):
        unit = m.group("unit")
        key = unit.lower()
        if key not in _ALL_UNIT_KEYS:
            continue
        if _COUNTER_WORD_RE.search(p.text[max(0, m.start() - 24):m.start()]):
            continue
        if len(unit) == 1 and unit.islower():
            continue                 # "3 m" is fine, "a 2 s delay" too, but "1 a" is a word
        fixes.append(BodyFix(p.index, m.start("sep"), m.end("sep"), m.group("sep"), NBSP,
                             "auto", "WORD-UNIT-01",
                             f"'{m.group(0)}': joined by a non-breaking space."))
        canonical = _UNIT_BY_LOWER.get(key)
        if (canonical and unit != canonical and len(canonical) > 1
                and key not in _AMBIGUOUS_UNIT_KEYS):
            fixes.append(BodyFix(p.index, m.start("unit"), m.end("unit"), unit, canonical,
                                 "suggest", "WORD-UNIT-02",
                                 f"'{unit}' → '{canonical}': standard unit symbol."))
    return fixes


_ADJACENT_CITES_RE = re.compile(
    r"\[(\d+(?:\s*[,\u2013-]\s*\d+)*)\](?:\s*,?\s*\[(\d+(?:\s*[,\u2013-]\s*\d+)*)\])+")


def _citation_fixes(p: _Para) -> list[BodyFix]:
    fixes = []
    for m in _ADJACENT_CITES_RE.finditer(p.text):
        numbers = re.findall(r"\[([^\]]+)\]", m.group(0))
        merged = "[" + ", ".join(n.strip() for n in numbers) + "]"
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0), merged, "auto",
                             "TXT-CITE-01", f"'{m.group(0)}' → '{merged}': one bracket."))
    return fixes


def _callout_fixes(p: _Para) -> list[BodyFix]:
    fixes = []
    for m in re.finditer(r"\bTab\.(\s*)(\d+)", p.text):
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0),
                             f"Table{m.group(1) or NBSP}{m.group(2)}", "auto", "TXT-TAB-01",
                             f"'{m.group(0)}': a table reference is never abbreviated."))
    for m in re.finditer(r"(?:^|(?<=[.!?]\s))(Figs?)\.(?=\s*\d)", p.text):
        full = "Figures" if m.group(1) == "Figs" else "Figure"
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0), full, "auto",
                             "TXT-FIG-01", f"'{m.group(0)}' starts a sentence: '{full}'."))
    for m in re.finditer(r"\b(Eqs?\.)(\s*)(\d+)\b(?!\s*\))", p.text):
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0),
                             f"{m.group(1)}{m.group(2) or NBSP}({m.group(3)})", "suggest",
                             "TXT-EQ-01", f"'{m.group(0)}': the number goes in parentheses."))
    for m in re.finditer(r"\b[Ee]quation(\s*)\(?(\d+)\)?", p.text):
        if m.start() == 0 or re.search(r"[.!?]\s*$", p.text[:m.start()]):
            continue
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0), f"Eq.{NBSP}({m.group(2)})",
                             "suggest", "TXT-EQ-01",
                             f"'{m.group(0)}' mid-sentence: 'Eq. ({m.group(2)})'."))
    return fixes


#: "Figure 3", "Figures 2 and 3" — the word, then a number.
_FIGURE_WORD_RE = re.compile(r"(?<![A-Za-z])(Figures?)([ \u00a0]+)(?=\(?\d)")


def _figure_word_fixes(p: _Para) -> list[BodyFix]:
    """BODY-FIG-01: "Figure 3" within a sentence becomes "Fig. 3".

    Only after a lower-case letter, a comma, a semicolon, a colon or a closing
    parenthesis, as in LaTeX papers (src.autofix.latex_body_edits), where the
    editors made the change four times in five; in Word papers 41 times in 51.
    """
    fixes = []
    for m in _FIGURE_WORD_RE.finditer(p.text):
        before = p.text[:m.start()].rstrip(" \u00a0\t")
        if not before or before[-1] not in "abcdefghijklmnopqrstuvwxyz,;:)":
            continue
        word = "Figs." if m.group(1) == "Figures" else "Fig."
        fixes.append(BodyFix(p.index, m.start(1), m.end(1), m.group(1), word, "suggest",
                             "BODY-FIG-01",
                             f"Within a sentence a figure is cited as '{word} 1'; 'Figure' is "
                             "written in full only at the start of one."))
    return fixes


def _in_link(text: str, start: int, end: int) -> bool:
    """Is ``text[start:end]`` part of a web or e-mail address?"""
    token_start = len(text[:start]) - len(re.split(r"\s", text[:start])[-1])
    token = text[token_start:end] + re.split(r"\s", text[end:])[0]
    return bool(re.search(r"/|@|www\.|\.(?:com|org|gov|edu|net|de|ch|jp|cn|fr|it|uk)\b", token,
                          re.IGNORECASE))


def _typo_fixes(p: _Para) -> list[BodyFix]:
    """BODY-TYPO-01/02: a word written twice; no space after a full stop."""
    from src.autofix.latex_body_edits import _DOUBLED_RE, _GOOD_DOUBLES, _NO_SPACE_RE

    fixes = []
    for m in _DOUBLED_RE.finditer(p.text):
        if m.group(1).lower() in _GOOD_DOUBLES or "\n" in m.group(2):
            continue
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0), m.group(1), "suggest",
                             "BODY-TYPO-01", f"'{m.group(1)}' is written twice."))
    for m in _NO_SPACE_RE.finditer(p.text):
        if _in_link(p.text, m.start(), m.end()):
            continue
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0),
                             f"{m.group(1)}. {m.group(2)}", "suggest", "BODY-TYPO-02",
                             "A space is missing after the full stop."))
    return fixes


_SMALL_WORDS = frozenset("a an and as at but by for from in into nor of on or per the to via vs with".split())


def _title_case(text: str) -> str:
    words = text.split(" ")
    out = []
    for i, w in enumerate(words):
        core = w.strip("()[]\"'“”,:;")
        if (i > 0 and core.lower() in _SMALL_WORDS) or not core or not core[0].isalpha():
            out.append(w)
        elif core.islower():
            out.append(w.replace(core, core[0].upper() + core[1:], 1))
        else:
            out.append(w)
    return " ".join(out)


def _heading_fixes(p: _Para, findings: list[Finding]) -> list[BodyFix]:
    style = p.style.lower()
    text = p.text
    fixes: list[BodyFix] = []
    if "heading" not in style or not text.strip():
        return fixes
    if len(text.split()) > 14:
        findings.append(Finding(
            check_id="WORD-STYLE-01", severity=Severity.WARNING,
            message=(f"A paragraph of body text is in the heading style '{p.style}': "
                     f"'{text[:80]}…'. Apply the body-text style."),
            original=text[:200]))
        return fixes
    numbered = re.match(r"^\s*((?:\d+(?:\.\d+)*|[IVX]+|[A-H])[.)]?\s+)(?=\S)", text)
    if numbered and ("section" in style or "subsection" in style or re.match(r"heading \d", style)):
        fixes.append(BodyFix(p.index, numbered.start(1), numbered.end(1), numbered.group(1), "",
                             "suggest", "WORD-HEAD-01",
                             f"'{text.strip()[:60]}': headings are not numbered."))
    if "subsection" in style or "third" in style or re.match(r"heading [23]\b", style):
        start = numbered.end(1) if numbered else 0
        body = text[start:]
        cased = _title_case(body)
        if cased != body:
            fixes.append(BodyFix(p.index, start, len(text), body, cased, "suggest",
                                 "WORD-HEAD-02", f"'{body.strip()}': subsection headings use Title Case."))
    return fixes


_CAPTION_RE = re.compile(r"^(?P<label>(?:Figure|Fig\.|FIG\.|Table|TABLE))\s*(?P<num>\d+)(?P<sep>\s*[-\u2013\u2014.:]?\s*)")


def _is_caption(p: _Para) -> bool:
    """A caption, not a sentence that starts "Figure 1 shows…" or "Figures 5–7 show…"."""
    m = _CAPTION_RE.match(p.text)
    if not m or len(p.text) < 8:
        return False
    if re.match(r"\d", p.text[m.end():]) and re.search(r"[-\u2013\u2014]", m.group("sep")):
        return False                       # "Figure 5–7 illustrate…": a range, not a label
    return "caption" in p.style.lower() or bool(re.search(r"[-\u2013\u2014.:]", m.group("sep")))


def _caption_fixes(p: _Para) -> list[BodyFix]:
    m = _CAPTION_RE.match(p.text)
    if not _is_caption(p) or m is None:
        return []
    fixes: list[BodyFix] = []
    figure = m.group("label").lower().startswith("fig")
    label = "Figure" if figure else "Table"
    wanted = f"{label} {m.group('num')}: "
    if m.group(0) != wanted:
        fixes.append(BodyFix(p.index, 0, m.end(), m.group(0), wanted, "suggest", "WORD-CAP-01",
                             f"'{m.group(0).strip()}' → '{wanted.strip()}': caption label form."))
    stripped = p.text.rstrip()
    if figure and not stripped.endswith((".", "?", "!")):
        fixes.append(BodyFix(p.index, len(stripped), len(stripped), "", ".", "suggest",
                             "WORD-CAP-02", "A figure caption ends with a full stop."))
    if not figure and stripped.endswith(".") and len(stripped.split()) <= 10 \
            and not re.search(r"[.!?]\s+\S", stripped[m.end():-1]):
        fixes.append(BodyFix(p.index, len(stripped) - 1, len(stripped), ".", "", "suggest",
                             "WORD-CAP-03", "A heading-style table caption has no full stop."))
    if not figure:
        fixes += _table_caption_case(p, m.end(), len(stripped))
    return fixes


def _table_caption_case(p: _Para, start: int, end: int) -> list[BodyFix]:
    """WORD-CAP-04: a table caption is a heading, in Title Case (one fix per run of words).

    The same rule and measurement as LaTeX's BODY-TAB-03 (src.autofix.latex_body_edits);
    the Word captions of IPAC'24: put in Title Case by the editors 52 times of 82.
    A caption of several sentences is left alone; a final full stop is outside.
    """
    from src.autofix.latex_body_edits import _SENTENCES_RE, title_case_runs

    core = p.text[start:end]
    if core.endswith("."):
        core = core[:-1]
    if _SENTENCES_RE.search(core) or len(re.findall(r"[A-Za-z]{2,}", core)) < 2:
        return []
    return [BodyFix(p.index, start + a, start + b, p.text[start + a:start + b], after, "suggest",
                    "WORD-CAP-04", "A table caption is a heading, in Title Case.")
            for a, b, after in title_case_runs(core)]


def _affiliation_fixes(p: _Para) -> list[BodyFix]:
    """FMT-AFF-01: no ZIP code in a US address (src.autofix.affiliations)."""
    from src.autofix.affiliations import CHECK_ID, MESSAGE, zip_code_fixes

    return [BodyFix(p.index, f.start, f.end, f.before, f.after, "suggest", CHECK_ID, MESSAGE)
            for f in zip_code_fixes(p.text)]


def _title_fixes(p: _Para) -> list[BodyFix]:
    """One suggestion for the whole title, not one per word."""
    from src.checks.word_front_checks import _title_word_ok

    fixes = []
    text = p.text
    visible = text[:len(text.rstrip("*†‡§¶ "))]
    core_end = len(visible.rstrip().rstrip(".,;:"))
    words = list(re.finditer(r"\S+", visible[:core_end]))
    wrong = [i for i, w in enumerate(words)
             if not _title_word_ok(w.group(0), words[i - 1].group(0) if i else "")]
    if wrong:
        start, end = words[wrong[0]].start(), words[wrong[-1]].end()
        segment = visible[start:end]
        fixed = " ".join(
            w if _title_word_ok(w, prev) else w.upper()
            for prev, w in zip([visible[:start].split()[-1] if visible[:start].split() else ""]
                               + segment.split()[:-1], segment.split()))
        if " ".join(segment.split()) == segment:
            fixes.append(BodyFix(p.index, start, end, segment, fixed, "suggest", "WORD-TITLE-01",
                                 "The title is in capitals, keeping units and names "
                                 "such as GeV or SwissFEL in their own case."))
    if visible.rstrip().endswith((".", ",", ";", ":")):
        end = len(visible.rstrip())
        fixes.append(BodyFix(p.index, end - 1, end, visible.rstrip()[-1], "", "suggest",
                             "FMT-TITLE-02", "The title must not end with punctuation."))
    return fixes


def _author_fixes(p: _Para) -> list[BodyFix]:
    from src.checks.word_front_checks import author_part

    names = author_part(p.text)
    fixes = []
    for m in re.finditer(r",?\s+and\s+", p.text[:len(names) + 5]):
        fixes.append(BodyFix(p.index, m.start(), m.end(), m.group(0), ", ", "suggest",
                             "WORD-AUTH-02", "Author names are separated by commas only."))
    # A full given name -> its initial ("Michael Duval" -> "M. Duval"), except
    # where the first word is probably a family name written first.
    from jacow_formatter.verify import _FAMILY_FIRST_NAMES
    for m in re.finditer(r"(?:(?<=^)|(?<=,\s)|(?<=\band\s))([A-Z][a-z]{2,})(?=\s+[A-Z][\w'\u2019\-]+)",
                         p.text[:len(names)]):
        if m.group(1).lower() in _FAMILY_FIRST_NAMES:
            continue
        fixes.append(BodyFix(p.index, m.start(1), m.end(1), m.group(1), m.group(1)[0] + ".",
                             "suggest", "FMT-AUTH-01",
                             f"'{m.group(1)}': JACoW lists authors as initials and surname."))
    return fixes


_ACRONYM_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,5}s?)\b")
_WELL_KNOWN = frozenset("""CERN RF DC AC LHC SLAC DESY KEK PSI GSI FEL SRF CW USA UK EU
IPAC JACOW PDF ID II III IV TM TE HOM PC CPU GPU URL DOI""".split())


def _acronym_finding(paras: list[_Para]) -> Finding | None:
    text = "\n".join(p.text for p in paras)
    seen: dict[str, int] = {}
    for m in _ACRONYM_RE.finditer(text):
        seen.setdefault(m.group(1).rstrip("s"), m.start())
    unexplained = []
    for acronym, first in seen.items():
        if acronym in _WELL_KNOWN or len(acronym) < 2:
            continue
        if text.count(acronym) < 2:
            continue
        window = text[max(0, first - 2):first + len(acronym) + 1]
        if "(" in window[:2] and ")" in window[-2:]:
            continue                                   # "… Physics Update (ESPPU)"
        if re.search(r"\(" + re.escape(acronym) + r"\)", text[first:]):
            later = text.find(f"({acronym})", first)
            if later > first:
                unexplained.append(f"{acronym} (expanded only later)")
                continue
        unexplained.append(acronym)
    if not unexplained:
        return None
    shown = ", ".join(unexplained[:10]) + (" …" if len(unexplained) > 10 else "")
    return Finding(check_id="TXT-ACR-01", severity=Severity.INFO,
                   message=(f"Acronyms not expanded at their first use: {shown}. Expand each "
                            "the first time it appears, in the abstract and in the body."),
                   original=shown)


# ---------------------------------------------------------------------------
# Figures and tables the text never refers to (FLOAT-REF-01)
# ---------------------------------------------------------------------------

#: A subfigure after its number: "4a", "4(a)", "4 (b)" — but not the "a" of "and".
_PART = r"(?:\s?\([a-z]\)|[a-z]\b)?"
#: "Fig. 3", "figs. 2 and 3", "Figure 4(a)", "Tables 1–3", "Tab. 2"; any space,
#: including the narrow no-break space some authors type after "Fig.".
_CALLOUT_RE = re.compile(
    r"(?<![A-Za-z])(Figs?\.|Figures?|Tables?|Tabs?\.)[\s\ufffc]*"
    r"(\d+" + _PART + r"(?:\s*(?:,|and|&|to|or|\u2013|\u2014|-)\s*\d+" + _PART + r")*)",
    re.IGNORECASE)


def _numbers(text: str) -> set[int]:
    out: set[int] = set()
    for a, b in re.findall(r"(\d+)" + _PART + r"(?:\s*(?:\u2013|\u2014|-|to)\s*(\d+))?", text):
        start = int(a)
        end = int(b) if b else start
        out.update(range(start, min(end, start + 50) + 1))
    return out


def unreferenced_floats(paras: list[_Para]) -> list[Finding]:
    """FLOAT-REF-01: a figure or table whose number the text never cites.

    The captions give each figure and table its number ("Figure 3: …"); the
    rest of the text cites them by number ("Fig. 3", "Tables 1 and 2"). A
    caption never cites itself, but may cite another figure, as a LaTeX
    caption may (src.checks.float_checks).
    """
    captions: list[tuple[str, int, str]] = []
    cited: dict[str, set[int]] = {"fig": set(), "tab": set()}
    for p in paras:
        text = p.text
        if _is_caption(p):
            m = _CAPTION_RE.match(p.text)
            if m:
                kind = "fig" if m.group("label").lower().startswith("fig") else "tab"
                captions.append((kind, int(m.group("num")), p.text))
                text = p.text[m.end():]      # another figure cited in a caption counts
        elif "heading" in p.style.lower() and len(p.text.split()) <= 14:
            continue                         # a heading; body text in a heading style is read
        for m in _CALLOUT_RE.finditer(text):
            kind = "fig" if m.group(1).lower().startswith("fig") else "tab"
            cited[kind] |= _numbers(m.group(2))
    findings = []
    seen: set[tuple[str, int]] = set()
    for kind, number, caption in captions:
        if (kind, number) in seen or number in cited[kind]:
            continue
        seen.add((kind, number))
        name = "Figure" if kind == "fig" else "Table"
        findings.append(Finding(
            check_id="FLOAT-REF-01", severity=Severity.WARNING,
            original=" ".join(caption.split())[:120],
            message=(f"{name} {number} is never referred to in the text. Every figure and "
                     "table is cited in the text, in order.")))
    return findings


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _before_references(paras: list[_Para]) -> list[_Para]:
    body: list[_Para] = []
    for p in paras:
        if is_references_heading(p.text.replace(OBJECT, "")):
            break
        body.append(p)
    return body


def _roles(body: list[_Para]) -> list[tuple[_Para, str]]:
    """Each non-empty paragraph before the references: ``title``, ``author``,
    ``skip`` (the abstract's heading) or ``text``.

    The title is the Title-styled paragraph (or the first); the author block is
    what is styled as such, or, without the JACoW styles, the paragraph after
    the title.
    """
    has_author_style = any("author" in p.style.lower() for p in body)
    out = []
    title_done = author_done = False
    for p in body:
        style = p.style.lower()
        if not p.text.strip():
            continue
        if not title_done and ("title" in style or p is body[0]):
            title_done = True
            out.append((p, "title"))
        elif not author_done and ("author" in style or not has_author_style):
            author_done = True
            out.append((p, "author"))
        elif "author" in style:
            out.append((p, "author"))
        elif "abstract_heading" in style.replace(" ", "_"):
            out.append((p, "skip"))
        else:
            out.append((p, "text"))
    return out


def running_text(doc_path: Path) -> list[_Para]:
    """The paragraphs of running text: not the title, authors, headings or captions."""
    body = _before_references(_paragraphs(doc_path))
    return [p for p, role in _roles(body)
            if role == "text" and "heading" not in p.style.lower() and not _is_caption(p)
            and not re.fullmatch(r"\s*abstract\s*", p.text, re.IGNORECASE)]


def span_correction(correction_id: str, tier: str, check_id: str, index: int, text: str,
                    start: int, end: int, after: str, message: str, **more) -> dict:
    """One correction of a span of a paragraph, as ``word_edits.json`` keeps it.

    ``before``/``after`` are the whole paragraph (what the tracked change is
    computed against); ``spans`` is the change itself; ``shown_*`` is the
    change with a little of the text around it, for the desk's cards.
    """
    context_start = max(0, start - 30)
    lead = "…" if context_start else ""
    shown = lambda s: s.replace(OBJECT, "[…]")  # noqa: E731
    return {
        "id": correction_id,
        "tier": tier,
        "check_id": check_id,
        "checks": [check_id],
        "reference": None,
        "paragraph_index": index,
        "before": text,
        "after": text[:start] + after + text[end:],
        "spans": [{"start": start, "end": end, "after": after}],
        "shown_before": lead + shown(text[context_start:end + 30]),
        "shown_after": lead + shown(text[context_start:start] + after + text[end:end + 30]),
        "message": message,
        "more": [],
        **more,
    }


def body_fixes(doc_path: Path, *, spelling: bool = False, model: str = "",
               ask=None) -> tuple[list[BodyFix], list[Finding], dict[int, str]]:
    """All main-text fixes, report-only findings, and each paragraph's text.

    With *spelling*, the words the word lists do not know are put to the local
    model (src.checks.spelling); *ask* stands in for it in tests.
    """
    paras = _paragraphs(doc_path)
    findings: list[Finding] = []
    fixes: list[BodyFix] = []
    body = _before_references(paras)
    found_by: dict[int, list[BodyFix]] = {}
    author_paras: list[_Para] = []
    text_paras: list[_Para] = []
    front = True                     # before the abstract: authors and affiliations
    for p, role in _roles(body):
        style = p.style.lower()
        if "abstract" in style or re.match(r"\s*abstract\b", p.text, re.I):
            front = False
        found: list[BodyFix] = []
        if role == "title":
            found += _title_fixes(p)
        elif role == "author":
            if p is next((q for q, r in _roles(body) if r == "author"), None):
                found += _author_fixes(p)
            found += _affiliation_fixes(p)
            author_paras.append(p)
        elif role == "skip":
            continue
        else:
            text_paras.append(p)
            if front and "heading" not in style:
                found += _affiliation_fixes(p)   # affiliations without the JACoW styles
            found += _heading_fixes(p, findings)
            if "heading" not in style:
                found += _caption_fixes(p)
                found += _citation_fixes(p) + _callout_fixes(p)
                found += _typo_fixes(p)
                if not _is_caption(p):
                    found += _figure_word_fixes(p)
            found += _unit_fixes(p)
        found_by[p.index] = found

    if spelling:
        from src.checks.spelling import word_spelling_fixes

        spelled, spelling_findings = word_spelling_fixes(
            [(p.index, p.text) for p in text_paras],
            [(p.index, p.text) for p in author_paras], model=model, ask=ask)
        findings.extend(spelling_findings)
        for index, start, end, before, after, message in spelled:
            found_by.setdefault(index, []).append(BodyFix(
                index, start, end, before, after, "suggest", "SPELL-01", message))

    by_index = {p.index: p for p in paras}
    for index, found in found_by.items():
        p = by_index[index]
        # A fix that would touch an equation, a picture or a field's own text
        # is left out; its problem stays reported.
        fixes += _without_overlaps([f for f in found if p.editable(f)])
    findings.extend(unreferenced_floats(text_paras))
    # From the abstract on: the title is in capitals by rule, and the author
    # block holds institute abbreviations, so neither says anything here.
    start = next((i for i, p in enumerate(body) if "abstract" in p.style.lower()), 0)
    acronyms = _acronym_finding([p for p in body[start:]
                                 if not re.search(r"heading|title|author", p.style.lower())])
    if acronyms:
        findings.append(acronyms)
    return fixes, findings, {p.index: p.text for p in paras}


def _without_overlaps(fixes: list[BodyFix]) -> list[BodyFix]:
    kept: list[BodyFix] = []
    for fix in sorted(fixes, key=lambda f: (f.start, -(f.end - f.start))):
        if any(fix.start < k.end and k.start < fix.end for k in kept):
            continue
        if any(fix.start == fix.end == k.start == k.end for k in kept):
            continue
        kept.append(fix)
    return kept


def apply_fixes(text: str, fixes: list[BodyFix]) -> str:
    """*text* with *fixes* (all on that paragraph) applied."""
    for fix in sorted(fixes, key=lambda f: f.start, reverse=True):
        text = text[:fix.start] + fix.after + text[fix.end:]
    return text
