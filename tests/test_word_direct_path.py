"""The direct Word path (Nov 2026): Word papers get the body help LaTeX papers get.

- Corrections are written *in place*: only the changed words become revisions,
  so links, equations, fields and the formatting of the rest survive (before,
  a paragraph holding a link was skipped, or rebuilt and flattened: 75 of 117
  reference corrections with a link lost their italics on the corpus).
- The reference reader finds lists it missed: "REFERENCE", a Word-numbered
  list, references typed in a heading style, a Mendeley bibliography.
- New suggestions: "Figure" -> "Fig." within a sentence, doubled words, missing
  spaces, spelling (local model, at preparation); grammar on demand on the desk.
- A figure or table never cited is reported for the author (FLOAT-REF-01).
"""
from __future__ import annotations

import http.client
import json
import threading
import time
import zipfile
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

docx = pytest.importorskip("docx")
from docx.opc.constants import RELATIONSHIP_TYPE as RT  # noqa: E402
from docx.oxml import OxmlElement, parse_xml  # noqa: E402
from docx.oxml.ns import nsdecls, qn  # noqa: E402

from src.output.docx_tracked import (  # noqa: E402
    ParagraphRewrite, apply_spans, diff_spans, write_tracked_docx,
)
from src.parser.docx_text import OBJECT, body_paragraphs, read_paragraph  # noqa: E402

NBSP = " "


# ---------------------------------------------------------------------------
# Building paragraphs
# ---------------------------------------------------------------------------

def _link(paragraph, text: str, url: str = "https://example.org/x"):
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


def _math(paragraph, text: str = "E"):
    paragraph._p.append(parse_xml(
        f'<m:oMath {nsdecls("m")}><m:r><m:t>{text}</m:t></m:r></m:oMath>'))


def _field(paragraph, instruction: str, shown: str):
    for kind, extra in (("begin", None), ("instr", instruction), ("separate", None)):
        run = paragraph.add_run()
        if kind == "instr":
            node = OxmlElement("w:instrText")
            node.text = extra
        else:
            node = OxmlElement("w:fldChar")
            node.set(qn("w:fldCharType"), kind)
        run._r.append(node)
    paragraph.add_run(shown)
    run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(end)


def _xml(path: Path) -> str:
    return zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")


def _accepted(path: Path) -> list[str]:
    """Each paragraph's text once every tracked change is accepted."""
    d = docx.Document(str(path))
    out = []
    for p in body_paragraphs(d):
        for gone in p._p.xpath(".//w:del"):
            gone.getparent().remove(gone)
        for added in p._p.xpath(".//w:ins"):
            parent = added.getparent()
            index = parent.index(added)
            for child in list(added):
                parent.insert(index, child)
                index += 1
            parent.remove(added)
        out.append(read_paragraph(p._p).text)
    return out


# ---------------------------------------------------------------------------
# Reading a paragraph
# ---------------------------------------------------------------------------

def test_the_text_of_a_paragraph_and_what_may_be_rewritten():
    d = docx.Document()
    p = d.add_paragraph("The beam, see ")
    _link(p, "https://example.org/x")
    p.add_run(" and energy ")
    _math(p)
    p.add_run(" in Figure ")
    _field(p, " SEQ Figure ", "3")
    p.add_run(" or ")
    _field(p, ' HYPERLINK "https://example.org" ', "our site")
    model = read_paragraph(p._p)
    text = model.text
    assert text == ("The beam, see https://example.org/x and energy " + OBJECT
                    + " in Figure 3 or our site")
    link = text.index("https")
    assert model.editable(link, link + 5)                  # a link's text can be corrected
    eq = text.index(OBJECT)
    assert not model.editable(eq, eq + 1)                  # an equation cannot
    assert not model.editable(eq - 1, eq + 1)
    number = text.index("3")
    assert not model.editable(number, number + 1)          # Word regenerates a SEQ number
    site = text.index("our site")
    assert model.editable(site, site + 3)                  # a HYPERLINK field's text can
    assert not model.editable(number - 2, number + 1)      # but not across a field's edge


def test_plain_paragraphs_read_as_python_docx_reads_them():
    d = docx.Document()
    p = d.add_paragraph("A\tline")
    p.add_run().add_break()
    p.add_run("two ")
    r = p.add_run("italic")
    r.italic = True
    assert read_paragraph(p._p).text == p.text


def test_a_bibliography_in_a_content_control_is_numbered_with_the_rest():
    d = docx.Document()
    d.add_paragraph("Body")
    sdt = parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="MENDELEY_BIBLIOGRAPHY"/>'
                    '</w:sdtPr><w:sdtContent><w:p><w:r><w:t>[1] A. Alpha, "T", 2020.</w:t>'
                    '</w:r></w:p></w:sdtContent></w:sdt>')
    d.element.body.insert(1, sdt)
    d.add_paragraph("After")
    texts = [read_paragraph(p._p).text for p in body_paragraphs(d)]
    assert texts == ["Body", '[1] A. Alpha, "T", 2020.', "After"]


# ---------------------------------------------------------------------------
# Writing in place
# ---------------------------------------------------------------------------

def test_a_correction_changes_only_its_words_and_keeps_formatting_and_links(tmp_path):
    d = docx.Document()
    p = d.add_paragraph("[1] A. Alpha, ")
    r = p.add_run("Physical Review Letters")
    r.italic = True
    p.add_run(", vol. 1, 2020, ")
    _link(p, "https://doi.org/10.1/x")
    source = tmp_path / "in.docx"
    d.save(str(source))
    before = read_paragraph(docx.Document(str(source)).paragraphs[0]._p).text
    after = before.replace("2020", "Jan. 2020").replace("https://doi.org/10.1/x", "doi:10.1/x")
    out = tmp_path / "out.docx"
    _, written, skipped = write_tracked_docx(source, out, [ParagraphRewrite(0, before, after)])
    assert written and not skipped
    xml = _xml(out)
    # The journal title is untouched and still italic; the link is still a link.
    assert "<w:i/></w:rPr><w:t>Physical Review Letters</w:t>" in xml
    assert "<w:hyperlink" in xml and "https://doi.org/10.1/x</w:delText>" in xml
    assert "Physical Review Letters</w:delText>" not in xml
    assert _accepted(out)[0] == after


def test_an_insertion_after_a_link_is_not_part_of_the_link(tmp_path):
    d = docx.Document()
    p = d.add_paragraph("See ")
    _link(p, "https://example.org/x")
    source = tmp_path / "in.docx"
    d.save(str(source))
    out = tmp_path / "out.docx"
    text = "See https://example.org/x"
    write_tracked_docx(source, out, [ParagraphRewrite(0, text, text + ".",
                                                      spans=[(len(text), len(text), ".")])])
    xml = _xml(out)
    link = xml[xml.index("<w:hyperlink"):xml.index("</w:hyperlink>")]
    assert "<w:ins" not in link
    assert _accepted(out)[0] == text + "."


def test_a_correction_touching_an_equation_is_refused_and_nothing_changes():
    d = docx.Document()
    p = d.add_paragraph("energy ")
    _math(p)
    p.add_run(" is is high")
    text = read_paragraph(p._p).text
    xml_before = p._p.xml
    eq = text.index(OBJECT)
    double = text.index("is is")
    # All or nothing: the good span is not written either.
    assert apply_spans(p._p, [(eq - 1, eq + 1, " "), (double, double + 5, "is")], "T") is None
    assert p._p.xml == xml_before
    assert apply_spans(p._p, [(double, double + 5, "is")], "T") == 1


def test_a_link_is_replaced_whole_in_the_word_diff():
    spans = diff_spans("see https://doi.org/10.1/x now", "see doi:10.1/x now")
    assert spans == [(4, 26, "doi:10.1/x")]


# ---------------------------------------------------------------------------
# The reference reader
# ---------------------------------------------------------------------------

def _numbered_paragraph(d, text: str):
    p = d.add_paragraph(text)
    ppr = p._p.get_or_add_pPr()
    ppr.append(parse_xml(f'<w:numPr {nsdecls("w")}><w:ilvl w:val="0"/><w:numId w:val="1"/>'
                         '</w:numPr>'))
    return p


def test_references_the_reader_used_to_miss(tmp_path):
    from src.parser.word_parser import parse_word

    d = docx.Document()
    d.add_paragraph("A TITLE", style="Title")
    d.add_paragraph("Text [1] and [2].")
    d.add_paragraph("REFERENCE")
    _numbered_paragraph(d, "A. Alpha, “One”, 2020.")
    _numbered_paragraph(d, "B. Beta, “Two”, 2021.")
    path = tmp_path / "a.docx"
    d.save(str(path))
    parsed = parse_word(path)
    assert [(r.n, r.auto_numbered) for r in parsed.references] == [(1, True), (2, True)]
    assert parsed.references[0].raw_text.startswith("A. Alpha")
    # "[1]" alone is a citation too (it used to need two characters).
    assert [c.number for c in parsed.citations] == [1, 2]


def test_references_typed_in_a_heading_style_stay_in_the_list(tmp_path):
    from src.parser.word_parser import parse_word

    d = docx.Document()
    d.add_paragraph("A TITLE", style="Title")
    d.add_paragraph("REFERENCES", style="Heading 1")
    d.add_paragraph("[1] H. Alpha, “Rapid cycling", style="Heading 2")
    d.add_paragraph("dipole magnet”, in Proc. IPAC’23, 2023.", style="Heading 2")
    d.add_paragraph("[2] M. Beta, “An overview”, 2024.", style="Heading 2")
    d.add_paragraph("APPENDIX", style="Heading 1")
    d.add_paragraph("[9] not a reference")
    path = tmp_path / "b.docx"
    d.save(str(path))
    parsed = parse_word(path)
    assert [r.n for r in parsed.references] == [1, 2]
    assert parsed.references[0].paragraph_count == 2


def test_a_mendeley_bibliography_is_read_and_said(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAGENT_OFFLINE", "1")
    from src.workflow.word_prescreen import prescreen_word

    folder = tmp_path / "MEN001"
    (folder / "Source_Files").mkdir(parents=True)
    d = docx.Document()
    d.add_paragraph("A TITLE", style="Title")
    d.add_paragraph("A. Alpha")
    d.add_paragraph("Text [1].")
    d.add_paragraph("REFERENCES")
    sdt = parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="MENDELEY_BIBLIOGRAPHY"/>'
                    '</w:sdtPr><w:sdtContent><w:p><w:r><w:t xml:space="preserve">[1] A. Alpha, '
                    '“A title”, Phys. Rev. Lett., vol. 1, p. 2, 2020.</w:t></w:r></w:p>'
                    '</w:sdtContent></w:sdt>')
    d.element.body.insert(len(d.element.body) - 1, sdt)
    d.save(str(folder / "Source_Files" / "MEN001.docx"))
    result = prescreen_word(folder)
    assert result.total_refs == 1
    assert any(f.check_id == "WORD-CITEMGR-01" and "Mendeley" in f.message
               for f in result.findings)


# ---------------------------------------------------------------------------
# The body rules
# ---------------------------------------------------------------------------

def _paper(tmp_path: Path, paragraphs, name: str = "WRD002") -> Path:
    """A Word paper; each item is text, (text, style) or a callable(document)."""
    folder = tmp_path / f"{name}-revision-1_author"
    (folder / "Source_Files").mkdir(parents=True)
    d = docx.Document()
    d.add_paragraph("A TITLE FOR THE PAPER", style="Title")
    d.add_paragraph("A. Alpha, B. Beta, Lab, City, Country")
    d.add_paragraph("Abstract")
    for item in paragraphs:
        if callable(item):
            item(d)
        elif isinstance(item, tuple):
            d.add_paragraph(item[0], style=item[1])
        else:
            d.add_paragraph(item)
    d.add_paragraph("REFERENCES")
    d.add_paragraph("[1] A. Alpha, “Title”, 2020.")
    d.save(str(folder / "Source_Files" / f"{name}.docx"))
    return folder


def _fixes(folder: Path, **kw):
    from src.autofix.word_body_fixes import body_fixes

    doc = next((folder / "Source_Files").glob("*.docx"))
    return body_fixes(doc, **kw)


def test_figure_within_a_sentence_becomes_fig(tmp_path):
    folder = _paper(tmp_path, [
        "The layout is shown in Figure 1 and the results in Figures 2 and 3.",
        "Figure 1 shows the layout of the machine.",
        "Figure 1: The layout of the machine.",
    ])
    fixes, _findings, _text = _fixes(folder)
    fig = [(f.before, f.after) for f in fixes if f.check_id == "BODY-FIG-01"]
    assert fig == [("Figure", "Fig."), ("Figures", "Figs.")]


def test_typing_errors(tmp_path):
    folder = _paper(tmp_path, [
        "The the beam was stable over the the whole run.it was long.",
        "Results are online at www.lab.org/Pages.Results and in that that file.",
    ])
    fixes, _f, _t = _fixes(folder)
    found = sorted((f.check_id, f.before, f.after) for f in fixes
                   if f.check_id.startswith("BODY-TYPO"))
    assert ("BODY-TYPO-01", "The the", "The") in found
    assert ("BODY-TYPO-01", "the the", "the") in found
    assert ("BODY-TYPO-02", "run.it", "run.it") not in found     # lower case after: no
    assert not any("Pages" in before for _c, before, _a in found)   # an address
    assert not any(before == "that that" for _c, before, _a in found)


def test_a_paragraph_with_a_link_is_corrected_like_any_other(tmp_path):
    def with_link(d):
        p = d.add_paragraph("The magnet reaches 14 T, see ")
        _link(p, "https://example.org/magnet")
        p.add_run(" for the design in Figure 2.")
    folder = _paper(tmp_path, [with_link, "Figure 2: The magnet."])
    fixes, _f, text = _fixes(folder)
    checks = {f.check_id for f in fixes}
    assert {"WORD-UNIT-01", "BODY-FIG-01"} <= checks


def test_a_fix_that_would_touch_an_equation_is_left_out(tmp_path):
    def with_math(d):
        p = d.add_paragraph("The energy ")
        _math(p, "E")
        p.add_run(" is 3 GeV, and the the rest is shown.")
    folder = _paper(tmp_path, [with_math])
    fixes, _f, text = _fixes(folder)
    for f in fixes:
        index = f.paragraph_index
        assert OBJECT not in text[index][f.start:f.end]
    assert any(f.check_id == "BODY-TYPO-01" for f in fixes)


def test_figures_and_tables_never_cited(tmp_path):
    folder = _paper(tmp_path, [
        "As figures 1 and 2 show, and Fig. 4 too, the parameters (Tab. 1) hold.",
        "Figure 5–7 illustrate the interfaces.",
        "Figure 1: One.",
        "Figure 2: Two, compared with Fig. 3.",
        "Figure 3: Three.",
        "Figure 4: Four.",
        "Figure 8: Eight, never cited.",
        "Table 1: Parameters",
        "Table 2: Never cited",
    ])
    fixes, findings, _t = _fixes(folder)
    uncited = sorted(f.message.split(" is never")[0] for f in findings
                     if f.check_id == "FLOAT-REF-01")
    assert uncited == ["Figure 8", "Table 2"]
    # "Figure 5–7 illustrate…" is a sentence, not a caption to relabel.
    assert not any(f.check_id == "WORD-CAP-01" and "5" in f.before for f in fixes)


# ---------------------------------------------------------------------------
# Spelling (a stand-in for the local model)
# ---------------------------------------------------------------------------

def _speller(word: str, where: str) -> dict:
    fixes = {"seperate": "separate", "michgan": "michigan"}
    if word.lower() in fixes:
        return {"misspelled": True, "correction": fixes[word.lower()]}
    return {"misspelled": False, "correction": ""}


def test_spelling_in_the_body_and_the_affiliations(tmp_path):
    folder = tmp_path / "SPL001"
    (folder / "Source_Files").mkdir(parents=True)
    d = docx.Document()
    d.add_paragraph("A TITLE", style="Title")
    authors = d.add_paragraph("A. Alpha")
    authors.add_run().add_break()
    authors.add_run("Michgan State University, East Lansing, USA")
    d.add_paragraph("We keep the two beams seperate in the arcs.")
    d.add_paragraph("REFERENCES")
    d.save(str(folder / "Source_Files" / "SPL001.docx"))
    fixes, _f, _t = _fixes(folder, spelling=True, ask=_speller)
    spelled = sorted((f.before, f.after) for f in fixes if f.check_id == "SPELL-01")
    assert spelled == [("Michgan", "Michigan"), ("seperate", "separate")]


def test_preparing_with_the_model_offers_spelling(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAGENT_OFFLINE", "1")
    from src.checks import spelling
    from src.workflow.word_prescreen import prescreen_word

    monkeypatch.setattr(spelling, "ask_model", _speller)
    folder = _paper(tmp_path, ["We keep the two beams seperate in the arcs of the ring."])
    result = prescreen_word(folder, llm=True)
    spelled = [c for c in result.corrections if c["check_id"] == "SPELL-01"]
    assert len(spelled) == 1 and spelled[0]["tier"] == "suggest"
    assert spelled[0]["spans"][0]["after"] == "separate"
    tracked = next((folder / "aiagent_prescreen").glob("*_tracked.docx"))
    assert "seperate</w:delText>" in _xml(tracked)


# ---------------------------------------------------------------------------
# Grammar on demand, and the desk
# ---------------------------------------------------------------------------

GRAMMAR_TEXT = ("The beam passes through a frequent tuning tasks before it reaches the target "
                "of the experiment and the detector behind it.")


def _grammar_ask(paragraph: str) -> list[dict]:
    if "frequent tuning tasks" in paragraph:
        return [{"before": "a frequent tuning tasks", "after": "a frequent tuning task",
                 "why": "agreement"},
                {"before": "has taken", "after": "took", "why": "tense"}]
    return []


@pytest.fixture()
def word_folder(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("AIAGENT_OFFLINE", "1")
    from src.workflow.word_prescreen import prescreen_word

    def with_math(d):
        p = d.add_paragraph("The energy ")
        _math(p)
        p.add_run(" grows linearly along the whole length of the accelerating structure "
                  "and its the main result here.")
    folder = _paper(tmp_path / "CONF", [GRAMMAR_TEXT, with_math,
                                        "The layout is shown in Figure 1 here.",
                                        "Figure 1: The layout."], name="GRM001")
    prescreen_word(folder)
    return folder


def test_grammar_corrections_keep_to_the_guard_and_the_text(word_folder: Path):
    from src.autofix import word_grammar

    doc = next((word_folder / "Source_Files").glob("*.docx"))

    def ask(paragraph: str) -> list[dict]:
        found = _grammar_ask(paragraph)
        if "…" in paragraph:          # the equation, as the model sees it
            found.append({"before": "energy … grows", "after": "energy grows"})
            found.append({"before": "its the main", "after": "it is the main"})
        return found

    corrections, summary = word_grammar.grammar_corrections(doc, ask=ask)
    assert summary["paragraphs"] == 2 and summary["proposed"] == 4
    kept = sorted((c["spans"][0]["after"], c["id"][0]) for c in corrections)
    assert kept == [("a frequent tuning task", "G"), ("it is the main", "G")]
    again, _ = word_grammar.grammar_corrections(doc, ask=ask)
    assert [c["id"] for c in again] == [c["id"] for c in corrections]


def test_grammar_shows_on_the_desk_and_goes_into_the_reviewed_file(word_folder: Path):
    from src.autofix import word_grammar
    from src.desk.finish import _write_reviewed_docx
    from src.desk.paper import Paper
    from src.desk.paper_view import view
    from src.desk.state import ReviewState

    doc = next((word_folder / "Source_Files").glob("*.docx"))
    corrections, summary = word_grammar.grammar_corrections(doc, ask=_grammar_ask)
    word_grammar.write(word_folder / "aiagent_prescreen", doc, corrections, summary, "stand-in")
    data = view(word_folder)
    cards = [d for d in data["decisions"] if d["check_id"] == "GRAMMAR-01"]
    assert len(cards) == 1 and cards[0]["scope"] == "body"
    assert cards[0]["modify_after"] == "a frequent tuning task"
    assert data["grammar"]["shown"] == 1
    assert all(d["line_label"] != "reference None" for d in data["decisions"])

    state = ReviewState.load(word_folder)
    state.decide(cards[0]["id"], "accepted")
    state.save(word_folder)
    _write_reviewed_docx(Paper(word_folder))
    reviewed = word_folder / "aiagent_prescreen" / "GRM001_reviewed.docx"
    assert any("through a frequent tuning task before" in t for t in _accepted(reviewed))


def test_grammar_found_in_another_version_of_the_file_is_not_shown(word_folder: Path):
    from src.autofix import word_grammar
    from src.desk.paper_view import view

    doc = next((word_folder / "Source_Files").glob("*.docx"))
    corrections, summary = word_grammar.grammar_corrections(doc, ask=_grammar_ask)
    word_grammar.write(word_folder / "aiagent_prescreen", doc, corrections, summary)
    d = docx.Document(str(doc))
    d.add_paragraph("A sentence the author added later.")
    d.save(str(doc))
    data = view(word_folder)
    assert data["grammar"]["stale"] is True
    assert not [c for c in data["decisions"] if c["check_id"] == "GRAMMAR-01"]


def test_preparing_again_keeps_a_grammar_decision(word_folder: Path):
    from src.autofix import word_grammar
    from src.desk.reprepare import prepare_keeping_work
    from src.desk.state import ReviewState
    from src.workflow.word_prescreen import prescreen_word

    doc = next((word_folder / "Source_Files").glob("*.docx"))
    corrections, summary = word_grammar.grammar_corrections(doc, ask=_grammar_ask)
    word_grammar.write(word_folder / "aiagent_prescreen", doc, corrections, summary)
    state = ReviewState.load(word_folder)
    state.decide(corrections[0]["id"], "accepted")
    state.save(word_folder)
    prepare_keeping_work(word_folder, prescreen_word)
    assert ReviewState.load(word_folder).decision_for(corrections[0]["id"]) == "accepted"


def test_the_editors_own_wording_goes_into_the_reviewed_file(word_folder: Path):
    from src.desk.finish import _write_reviewed_docx
    from src.desk.paper import Paper
    from src.desk.paper_view import view
    from src.desk.state import ReviewState

    card = next(d for d in view(word_folder)["decisions"] if d["check_id"] == "BODY-FIG-01")
    assert card["modify_before"] == "Figure" and card["modify_after"] == "Fig."
    state = ReviewState.load(word_folder)
    state.set_edit_text(card["id"], "Fig. no.")
    state.save(word_folder)
    shown = next(d for d in view(word_folder)["decisions"] if d["id"] == card["id"])
    assert "shown in Fig. no. 1" in shown["edited_shown"]
    _write_reviewed_docx(Paper(word_folder))
    reviewed = word_folder / "aiagent_prescreen" / "GRM001_reviewed.docx"
    assert "The layout is shown in Fig. no. 1 here." in _accepted(reviewed)


@pytest.fixture()
def word_desk(word_folder: Path, tmp_path: Path, monkeypatch):
    from src.autofix import grammar
    from src.desk.server import DeskHandler, JobRunner

    monkeypatch.setattr(grammar, "ask_model", _grammar_ask)

    def start(llm: bool) -> int:
        handler = partial(DeskHandler, root=word_folder.parent, jobs=JobRunner(llm=llm),
                          home=tmp_path / "home")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return httpd.server_address[1]

    servers: list[ThreadingHTTPServer] = []
    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


def _call(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers={
        "Host": f"127.0.0.1:{port}", "Content-Type": "application/json",
        "Origin": f"http://127.0.0.1:{port}"})
    response = conn.getresponse()
    data = json.loads(response.read() or b"{}")
    conn.close()
    return response.status, data


def test_the_word_grammar_check_needs_the_model(word_desk, word_folder: Path):
    from urllib.parse import quote

    port = word_desk(False)
    status, data = _call(port, "POST", "/api/grammar", {"folder": str(word_folder)})
    assert status == 400 and "local model" in data["error"]
    _, paper = _call(port, "GET", "/api/paper?folder=" + quote(str(word_folder)))
    assert paper["grammar"]["available"] is False


def test_the_word_grammar_check_runs_in_the_background(word_desk, word_folder: Path):
    from urllib.parse import quote

    port = word_desk(True)
    status, data = _call(port, "POST", "/api/grammar", {"folder": str(word_folder)})
    assert status == 200
    job_id = data["job"]["id"]
    for _ in range(100):
        _, job = _call(port, "GET", "/api/job?id=" + job_id)
        if job.get("finished"):
            break
        time.sleep(0.05)
    assert job["finished"] and not job["errors"]
    _, paper = _call(port, "GET", "/api/paper?folder=" + quote(str(word_folder)))
    assert paper["grammar"]["shown"] == 1 and paper["grammar"]["job"] is None
    assert any(d["check_id"] == "GRAMMAR-01" and d["modify_after"] == "a frequent tuning task"
               for d in paper["decisions"])


def test_an_opendocument_submission_is_not_taken_for_a_word_one(tmp_path):
    """JACoW no longer has an OpenOffice template. An .odt alone used to be sent down
    the Word path and fail there ("No Word document found"); now it is not prepared
    at all, like a PDF alone, and the desk does not list it."""
    from src.desk.state import submission_folders
    from src.workflow.prescreen import detect_source_format

    folder = tmp_path / "MOPS30-revision-1_author" / "Source_Files"
    folder.mkdir(parents=True)
    (folder / "MOPS30.odt").write_bytes(b"PK")
    (folder / "MOPS30.pdf").write_bytes(b"%PDF")
    assert detect_source_format(folder.parent) == "unknown"
    assert submission_folders(tmp_path) == []
