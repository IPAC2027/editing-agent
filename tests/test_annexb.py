"""src.annexb: every reference in the exact layout of Appendix B of the JACoW style guide.

Offline unless a test fakes a registry (tests/conftest.py blocks Crossref, DataCite,
refs.jacow.org, abbrevIso, JabRef and the JACoW conference list).
"""
from __future__ import annotations

import json
import re

import pytest

from src import references
from src.annexb import conferences, journals
from src.annexb.categories import CATEGORIES, HEADINGS
from src.annexb.engine import build, finish, format_reference
from src.edits import Tier
from src.refcheck import doi as registry
from tests.data.annexb_examples import EXAMPLES


def offline(text: str):
    p, out = build(text, online=False)
    return finish(p, out)


# ---------------------------------------------------------------------------
# Appendix B itself
# ---------------------------------------------------------------------------

def test_there_are_sixteen_kinds_as_in_appendix_b():
    assert sorted({c.number for c in CATEGORIES.values()}) == list(range(1, 17))
    assert len(HEADINGS) == 16


@pytest.mark.parametrize("kind,text", EXAMPLES, ids=[f"{k}-{i}" for i, (k, _) in
                                                     enumerate(EXAMPLES)])
def test_every_appendix_b_example_comes_out_exactly_as_printed(kind, text):
    out = offline(text)
    assert out.category == kind
    assert out.text == text
    assert out.conforms and not out.missing


def test_the_latex_form_is_jacows_own():
    out = offline(EXAMPLES[1][1])
    assert out.latex == ("A.~Alpha and B.~T.~Beta, “An overview of modern control systems”, in "
                         "\\emph{Proc.\\ ICALEPCS'23}, Cape Town, South Africa, Oct. 2023, "
                         "pp.~57-59. \\doi{10.18429/JACoW-ICALEPCS2023-PAPERID}")
    journal = offline(EXAMPLES[7][1])
    assert journal.latex.startswith("A.~Alpha \\emph{et al.}, “Title of paper published in "
                                    "journal”, \\emph{Phys. Rev. Lett.}, vol.~114, no.~5, ")


def test_latex_keeps_math_and_escapes_the_rest():
    out = offline("A. Alpha, “Nb$_3$Sn & Nb cavities at 100%”, Phys. Rev. Lett., vol. 1, "
                  "p. 2, 2020.")
    assert "“Nb$_3$Sn \\& Nb cavities at 100\\%”" in out.latex


# ---------------------------------------------------------------------------
# Real references, rewritten
# ---------------------------------------------------------------------------

REAL = [
    # authors family name first, journal numbers without vol./p.
    ("Zampetakis, M., Antoniou, F., “Interplay of space charge”, Phys. Rev. Accel. Beams 27, "
     "064403, Mar. 2024. doi:10.1103/PhysRevAccelBeams.27.064403",
     "M. Zampetakis and F. Antoniou, “Interplay of space charge”, Phys. Rev. Accel. Beams, "
     "vol. 27, p. 064403, Mar. 2024. doi:10.1103/PhysRevAccelBeams.27.064403"),
    # seven authors: et al. (Table 2); the journal's full name -> Annex C
    ("A. Alpha, B. Beta, C. Gamma, D. Delta, E. Epsilon, Z. Zeta, and E. Eta, “Exotic beams”, "
     "Physical Review Letters, vol. 1, p. 013501, 1998.",
     "A. Alpha et al., “Exotic beams”, Phys. Rev. Lett., vol. 1, p. 013501, 1998."),
    ("S. Posen et al., “Advances in Nb$_3$Sn cavities”, Superconductor Science and Technology, "
     "vol. 34, no. 2, p. 025007, 2021.",
     "S. Posen et al., “Advances in Nb$_3$Sn cavities”, Supercond. Sci. Technol., vol. 34, "
     "no. 2, p. 025007, 2021."),
    # a typo in the journal's name; Annex C's own "App." is ISO 4's "Appl."
    ("A. Alpha, “Diamond detectors”, Physical Reveiw Letters, vol. 103, p. 103504, 2013.",
     "A. Alpha, “Diamond detectors”, Phys. Rev. Lett., vol. 103, p. 103504, 2013."),
    ("A. Alpha, “Diamond detectors”, Applied Physics Letters, vol. 103, p. 103504, 2013.",
     "A. Alpha, “Diamond detectors”, Appl. Phys. Lett., vol. 103, p. 103504, 2013."),
    # an arXiv web address: month and year from the identifier, its DOI
    ("C. Balazs et al., “A linear collider vision”, https://arxiv.org/pdf/2503.19983.",
     "C. Balazs et al., “A linear collider vision”, Mar. 2025. doi:10.48550/arXiv.2503.19983"),
    # a submitted paper names no journal
    ("G. D. Read, “Title of paper”, submitted to Phys. Rev. Lett.",
     "G. D. Read, “Title of paper”, submitted for publication."),
    # a talk: the conference's long name becomes its label
    ("A. Alpha, “A talk”, presented at the 6th International Particle Accelerator Conference, "
     "Richmond, VA, USA, May 2015, unpublished.",
     "A. Alpha, “A talk”, presented at IPAC’15, Richmond, VA, USA, May 2015, unpublished."),
    ("Julia Packages, BenchmarkTools.jl. [Online]. Available: "
     "https://juliapackages.com/p/benchmarktools",
     "Julia Packages, BenchmarkTools.jl, https://juliapackages.com/p/benchmarktools"),
    # a state written out; a report number without "Rep."
    ("J.F. Benesch, “Corrector concept for FFA arcs”, Jefferson Lab, Newport News, Virginia, "
     "USA, JLAB-TN-23-016, March 2023.",
     "J. F. Benesch, “Corrector concept for FFA arcs”, Jefferson Lab, Newport News, VA, USA, "
     "Rep. JLAB-TN-23-016, Mar. 2023."),
    # Cyrillic letters that look Latin ("РАС2003", "рр.")
    ("М. Р. Kelly et al., “Microphonics measurements”, in Proc. РАС2003, Portland, OR, USA, "
     "May 2003, рр. 1291-1293.",
     "M. P. Kelly et al., “Microphonics measurements”, in Proc. PAC’03, Portland, OR, USA, "
     "May 2003, pp. 1291-1293."),
    ("A. P. Shishlo, private communication, 2022.",
     "A. P. Shishlo, private communication, 2022."),
    ("A. Student, “Title of thesis”, PhD thesis, Michigan State University, East Lansing, MI, "
     "USA, 2020.",
     "A. Student, “Title of thesis”, Ph.D. thesis, Michigan State University, East Lansing, MI, "
     "USA, 2020."),
    # a book in physics style, details in brackets; a suffix; the edition
    ("H.P. Alpha and T.M. Beta, Jr., Principles of Beam-Driven Lasers (Springer Nature, Cham, "
     "Switzerland, 2024), 4th Edition.",
     "H. P. Alpha and T. M. Beta, Jr., Principles of Beam-Driven Lasers, 4th ed. Cham, "
     "Switzerland: Springer Nature, 2024."),
    # no title (the record would give it), journal block alone
    ("H.P. Alpha, P.J.M. van der Beta, D. Gamma, I.D. Delta, and P. Epsilon, New J. Phys. 19, "
     "023020 (2017).",
     "H. P. Alpha, P. J. M. van der Beta, D. Gamma, I. D. Delta, and P. Epsilon, New J. Phys., "
     "vol. 19, p. 023020, 2017."),
    ("A. Vettel, “Design study for a compact x-ray source”, Proc. IEEE 1995 Particle "
     "Accelerator Conference, Dallas, TX, USA, May 1995, pp. 183-185.",
     "A. Vettel, “Design study for a compact x-ray source”, in Proc. PAC’95, Dallas, TX, USA, "
     "May 1995, pp. 183-185."),
]


@pytest.mark.parametrize("raw,expected", REAL)
def test_real_references_come_out_in_the_layout(raw, expected):
    assert offline(raw).text == expected


def test_what_no_source_gave_is_named_and_never_invented():
    out = offline("A. Alpha, “Title of a paper”, in Proc. IPAC’23.")
    assert out.text == "A. Alpha, “Title of a paper”, in Proc. IPAC’23, 2023."
    assert out.missing == ["city", "country", "month", "pages"]
    assert any(p.code == "REF-MISSING" and p.field == "pages" for p in out.problems)


def test_what_the_layout_has_no_room_for_is_dropped_and_named():
    out = offline("A. Vettel, “Design study”, Proc. IEEE 1995 Particle Accelerator Conference, "
                  "Dallas, TX, USA, May 1995, Vol. 183, IEEE Cat. No. 95CH35843, pp. 1-3.")
    assert "183" not in out.text
    assert "volume “183”" in out.dropped and "IEEE Cat. No. 95CH35843" in out.dropped


def test_a_doi_in_any_form_is_written_doi_and_last():
    for written in ("doi: 10.1063/1.345708", "https://doi.org/10.1063/1.345708",
                    "DOI:10.1063/1.345708.", "https://doi:10.1063/1.345708"):
        out = offline(f"A. Alpha, “Diamond”, Phys. Rev. Lett., vol. 67, p. 983, 1990. {written}")
        assert out.text.endswith("1990. doi:10.1063/1.345708"), written


# ---------------------------------------------------------------------------
# Completing from the registries (faked)
# ---------------------------------------------------------------------------

def fake_registries(monkeypatch, *, refdb=None, crossref=None, datacite=None):
    refdb = refdb or []
    crossref = {k.lower(): v for k, v in (crossref or {}).items()}
    datacite = {k.lower(): v for k, v in (datacite or {}).items()}

    def get(url, params=None, service="crossref"):
        if url == "https://refs.jacow.org/internal/text":
            return 200, {"query": refdb}
        if url.startswith("https://api.crossref.org/works/"):
            item = crossref.get(url.split("/works/", 1)[1].lower())
            return (200, {"message": item}) if item else (404, None)
        if url == "https://api.crossref.org/works":
            return 200, {"message": {"items": list(crossref.values())}}
        if url.startswith("https://api.datacite.org/dois/"):
            item = datacite.get(url.split("/dois/", 1)[1].lower())
            return (200, {"data": item}) if item else (404, None)
        if url.startswith("https://api.datacite.org/dois"):
            return 200, {"data": []}
        if url.startswith("https://doi.org/api/handles/"):
            return 404, None
        raise AssertionError(url)

    monkeypatch.setattr(registry, "_get", get)


IBIC = {"id": 96292, "doi": "10.18429/JACoW-IBIC2020-TUPP37",
        "name": "I. Mateu, M. Alpha, and B. Beta, \u201cA Beam Profile Monitor for High Energy "
                "Proton Beams Using Microfabrication Techniques\u201d, in <em>Proc. 9th Int. Beam "
                "Instrumentation Conf. (IBIC'20)</em>, Santos, Brazil, Sep. 2020, pp. 86-89."}


def test_a_jacow_paper_is_completed_from_refs_jacow_org(monkeypatch):
    fake_registries(monkeypatch, refdb=[IBIC], datacite={
        "10.18429/JACoW-IBIC2020-TUPP37": {"attributes": {
            "doi": "10.18429/JACoW-IBIC2020-TUPP37",
            "titles": [{"title": "A Beam Profile Monitor for High Energy Proton Beams Using "
                                 "Microfabrication Techniques"}],
            "creators": [{"familyName": "Mateu"}], "publicationYear": 2020,
            "types": {"resourceTypeGeneral": "ConferencePaper"}}}})
    out = format_reference("I. Mateu et al., “A beam profile monitor for high energy proton beams "
                           "using microfabrication techniques”, IBIC 2020.", llm=False)
    assert out.text == ("I. Mateu, M. Alpha, and B. Beta, “A beam profile monitor for high "
                        "energy proton beams using microfabrication techniques”, in Proc. "
                        "IBIC’20, Santos, Brazil, Sep. 2020, pp. 86-89. "
                        "doi:10.18429/JACoW-IBIC2020-TUPP37")
    assert not out.missing
    assert "refs.jacow.org" in out.sources
    assert any("et al." in c and "refs.jacow.org" in c for c in out.changes)


def test_a_record_that_itself_says_et_al_does_not_shorten_the_list(monkeypatch):
    record = dict(IBIC, name=IBIC["name"].replace("I. Mateu, M. Alpha, and B. Beta",
                                                  "I. Mateu et al."))
    fake_registries(monkeypatch, refdb=[record])
    out = format_reference("I. Mateu et al., “A beam profile monitor for high energy proton beams "
                           "using microfabrication techniques”, in Proc. IBIC’20.", llm=False)
    assert out.text.startswith("I. Mateu et al., “A beam profile")


def test_a_venue_comes_from_the_jacow_conference_list(monkeypatch):
    fake_registries(monkeypatch)
    monkeypatch.setattr(conferences, "venue", lambda label: {
        "city": "Venice", "country": "Italy", "month": "May"} if label.text == "IPAC’23" else {})
    out = format_reference("A. Alpha, “Title of a paper”, in Proc. IPAC’23, pp. 1-4.", llm=False)
    assert out.text == "A. Alpha, “Title of a paper”, in Proc. IPAC’23, Venice, Italy, May 2023, pp. 1-4."
    assert any("JACoW conference list" in c for c in out.changes)


PRL = {"DOI": "10.1103/physrevlett.114.050511", "type": "journal-article",
       "title": ["Title of paper published in journal"],
       "author": [{"family": "Alpha", "given": "Andrew"}, {"family": "Beta", "given": "Bob T."}],
       "issued": {"date-parts": [[2014, 2]]}, "container-title": ["Physical Review Letters"],
       "short-container-title": ["Phys. Rev. Lett."], "volume": "114", "issue": "5",
       "article-number": "050511",
       "resource": {"primary": {"URL": "https://link.aps.org/doi/10.1103/PhysRevLett.114.050511"}}}


def test_a_journal_article_is_completed_from_its_dois_record(monkeypatch):
    fake_registries(monkeypatch, crossref={"10.1103/physrevlett.114.050511": PRL})
    out = format_reference("A. Alpha et al., “Title of paper published in journal”, Physical "
                           "Review Letters, 2014. doi:10.1103/physrevlett.114.050511", llm=False)
    assert out.text == ("A. Alpha and B. T. Beta, “Title of paper published in journal”, Phys. "
                        "Rev. Lett., vol. 114, no. 5, p. 050511, Feb. 2014. "
                        "doi:10.1103/PhysRevLett.114.050511")


def test_a_missing_title_is_taken_from_the_dois_record(monkeypatch):
    fake_registries(monkeypatch, crossref={"10.1103/physrevlett.114.050511": PRL})
    out = format_reference("A. Alpha, Phys. Rev. Lett. 114, 050511 (2014). "
                           "doi:10.1103/PhysRevLett.114.050511", llm=False)
    assert "“Title of paper published in journal”" in out.text
    assert any(c.startswith("title added from Crossref") for c in out.changes)


def test_a_journal_not_in_annex_c_is_abbreviated_with_abbreviso(monkeypatch):
    monkeypatch.setattr(journals, "_fetch_text", lambda url, service: (
        "J. Phys. D: Appl. Phys." if "abbreviso" in url else None))
    assert journals.abbreviate("Journal of Physics D: Applied Physics") == \
        ("J. Phys. D: Appl. Phys.", "abbrevIso", "")
    # an abbreviation already written is never sent there (it would be garbled)
    assert journals.abbreviate("Prog. Theor. Exp. Phys.")[0] == "Prog. Theor. Exp. Phys."


# ---------------------------------------------------------------------------
# The local model reads; it never writes
# ---------------------------------------------------------------------------

UNREADABLE = ("Smith John and Doe Jane. Beam halo studies; Particle Accelerators "
              "vol 12 p 45-50 (1983)")


def test_the_model_reads_a_reference_the_rules_cannot(monkeypatch):
    from src.llm import client
    monkeypatch.setattr(client, "is_enabled", lambda: True)
    answer = {"kind": "journal", "authors": "Smith John and Doe Jane",
              "title": "Beam halo studies", "journal": "Particle Accelerators", "volume": "12",
              "pages": "45-50", "year": "1983"}
    monkeypatch.setattr(client, "chat", lambda *a, **k: json.dumps(answer))
    out = format_reference(UNREADABLE, lookups=False, llm=True)
    assert out.parsed_by == "model"
    assert out.category == "journal"
    assert "“Beam halo studies”" in out.text and "vol. 12" in out.text and "pp. 45-50" in out.text


def test_a_model_answer_that_is_not_in_the_reference_is_refused(monkeypatch):
    from src.llm import client
    monkeypatch.setattr(client, "is_enabled", lambda: True)
    asked = []

    def chat(system, user, **kw):
        asked.append(user)
        return json.dumps({"kind": "journal", "title": "Beam Halo Studies at CERN",
                           "journal": "Particle Accelerators"})
    monkeypatch.setattr(client, "chat", chat)
    out = format_reference(UNREADABLE, lookups=False, llm=True)
    assert len(asked) == 2 and "is not in the reference" in asked[1]
    assert out.parsed_by == "rules"


# ---------------------------------------------------------------------------
# The paths that use it
# ---------------------------------------------------------------------------

def test_screen_reference_offers_the_layout_as_the_editors_decision():
    result = references.screen_reference(
        "Zampetakis, M., Antoniou, F., “Interplay of space charge”, Phys. Rev. Accel. Beams 27, "
        "064403, Mar. 2024. doi:10.1103/PhysRevAccelBeams.27.064403", label="Reference [2]",
        offline=True)
    assert result.tier is Tier.SUGGEST
    assert result.after.startswith("M. Zampetakis and F. Antoniou, “Interplay")
    assert result.latex.startswith("M.~Zampetakis and F.~Antoniou")
    assert result.message.startswith("Reference [2]: Rewritten in Appendix B's periodical "
                                     "layout: authors as initials and family name")
    assert result.category == "journal"


def test_a_reference_already_in_the_layout_is_left_alone():
    result = references.screen_reference(EXAMPLES[0][1], offline=True)
    assert result.after is None and result.tier is None


def test_an_engine_failure_leaves_the_reference_as_written(monkeypatch):
    import src.annexb as annexb
    monkeypatch.setattr(annexb, "format_reference", lambda *a, **k: 1 / 0)
    result = references.screen_reference("A. Alpha, “T”, 2020.", offline=True)
    assert result.after is None
    assert result.findings[0].check_id == "FMT-REF-03" and "NOT CHECKED" in result.findings[0].message


def test_a_bibitem_gets_the_latex_layout(tmp_path):
    from src.autofix.reference_edits import bibitem_rewrite_edits
    from src.parser.latex_parser import parse_latex
    tex = tmp_path / "p.tex"
    tex.write_text("\\documentclass{jacow}\\begin{document}Text~\\cite{a}.\n"
                   "\\begin{thebibliography}{9}\n\\bibitem{a}\nZampetakis, M., Antoniou, F., "
                   "``Interplay of space charge'', \\textit{Phys. Rev. Accel. Beams} 27, 064403, "
                   "Mar. 2024.\n\\end{thebibliography}\n\\end{document}\n", encoding="utf-8")
    paper = parse_latex(tex)
    edits, _ = bibitem_rewrite_edits(tex.read_text(encoding="utf-8"), paper, offline=True)
    assert len(edits) == 1
    assert edits[0].after.strip() == ("M.~Zampetakis and F.~Antoniou, “Interplay of space "
                                      "charge”, \\emph{Phys. Rev. Accel. Beams}, vol.~27, "
                                      "p.~064403, Mar. 2024.")


# ---------------------------------------------------------------------------
# BibTeX: the fields jacow.bbx needs to print Appendix B's layout
# ---------------------------------------------------------------------------

from src.annexb import bib  # noqa: E402

MESSY_BIB = r"""@inproceedings{conf,
  author    = {Alpha, A. and Beta, B. T.},
  title     = {An Overview of Modern Control Systems at {CERN}},
  booktitle = {Proceedings of the 19th Int. Conf. on Accelerator and Large Experimental Physics Control Systems (ICALEPCS 2023)},
  address   = {Cape Town, South Africa},
  month     = oct,
  year      = {2023},
  volume    = {19},
  pages     = {57-59},
  doi       = {10.18429/JACoW-ICALEPCS2023-PAPERID}
}
@article{jour,
  author  = {Alpha, A. and Beta, B.},
  title   = {Title of paper published in journal},
  journal = {Physical Review Letters},
  shortjournal = {PRL},
  volume  = {114},
  number  = {5},
  pages   = {050511},
  year    = {2014},
  doi     = {10.1103/PhysRevLett.114.050511}
}
@misc{arx,
  author  = {Alpha, A.},
  title   = {Title of arXiv preprint},
  journal = {arXiv preprint arXiv:2501.10602},
  year    = {2025}
}
@misc{web,
  title = {EPICS},
  url   = {https://www.epics-controls.org},
  year  = {2024}
}
@book{book,
  author    = {Alpha, A.},
  title     = {Title of Book},
  edition   = {2nd},
  publisher = {MIT Press},
  address   = {Cambridge, MA, USA},
  year      = {1986}
}
"""


def test_bib_entries_are_set_for_jacow_bbx():
    results = {r.key: r for r in bib.check_entries(MESSY_BIB, lookups=False, llm=False)}
    conf = results["conf"].after
    assert "booktitle = {Proc. ICALEPCS'23}" in conf
    assert "venue = {Cape Town, South Africa}" in conf and "eventdate = {2023-10}" in conf
    assert "volume" not in conf and "pages     = {57--59}" not in conf and "57--59" in conf
    # jacow.bbx sentence-cases it to exactly the right title, so the title is left alone
    assert "title     = {An Overview of Modern Control Systems at {CERN}}" in conf
    assert results["conf"].expected == (
        "A. Alpha and B. T. Beta, “An overview of modern control systems at CERN”, in Proc. "
        "ICALEPCS’23, Cape Town, South Africa, Oct. 2023, pp. 57-59. "
        "doi:10.18429/JACoW-ICALEPCS2023-PAPERID")
    jour = results["jour"].after
    assert "journal = {Phys. Rev. Lett.}" in jour and "shortjournal" not in jour
    arx = results["arx"].after
    assert arx.startswith("@article{arx,") and "journal" not in arx
    assert "date = {2025-01}" in arx and "doi = {10.48550/arXiv.2501.10602}" in arx
    web = results["web"].after
    assert web.startswith("@online{web,") and "title = {{EPICS}}" in web and "year" not in web
    book = results["book"].after
    assert "title = {{Title of Book}}" in book and "titleaddon = {2nd ed.}" in book


def test_an_entry_already_right_is_left_alone():
    right = (r"@article{jour, author={Alpha, A. and Beta, B.}, title={Title of paper}, "
             r"journal={Phys. Rev. Lett.}, volume={114}, number={5}, pages={050511}, "
             r"year={2014}, doi={10.1103/PhysRevLett.114.050511}}")
    edits, _ = bib.bib_edits(right, "refs.bib", lookups=False, llm=False)
    assert edits == []


def test_braces_keep_exactly_the_capitals_sentence_case_must_keep():
    title = "Beam studies at the Oak Ridge National Laboratory with SwissFEL and Nb$_3$Sn"
    braced = bib.braced_title(title)
    assert "{Oak Ridge National Laboratory}" in braced and "{SwissFEL}" in braced
    assert bib.make_sentence_case(braced) == title


def test_the_bib_path_prints_appendix_b_with_the_jacow_class():
    fixed = "\n".join(r.after for r in bib.check_entries(MESSY_BIB, lookups=False, llm=False))
    printed = bib.render_with_jacow(fixed)
    if printed is None:
        pytest.skip("TeX, biber or pdftotext not available")
    results = {r.key: r for r in bib.check_entries(fixed, lookups=False, llm=False)}

    def canon(t):
        return re.sub(r"\s+", "", t.replace("–", "-").replace("’", "'"))
    for key in ("conf", "jour", "arx", "web", "book"):
        assert canon(printed[key]) == canon(results[key].expected), key



# ---------------------------------------------------------------------------
# A paper of the conference being edited: kind 3, "this conference"
# ---------------------------------------------------------------------------

IPAC24 = conferences.Label("IPAC", "2024")
BERG = ("J.S. Berg et al., “The hadron storage ring lattice of the Electron-Ion Collider”, "
        "presented at IPAC'24, Nashville, TN, USA, May 2024, paper MOPC93")


def test_a_paper_of_the_conference_being_edited_is_this_conference():
    """IPAC'24: the editors wrote ", this conference." 84 times in 133 papers; we wrote
    "unpublished" because nothing told the engine which conference the paper was for."""
    with conferences.at_conference(IPAC24):
        out = offline(BERG)
    assert out.category == "conference_current"
    assert out.text == ("J. S. Berg et al., “The hadron storage ring lattice of the "
                        "Electron-Ion Collider”, presented at IPAC’24, Nashville, TN, USA, "
                        "May 2024, paper MOPC93, this conference.")


def test_another_conference_or_none_known_is_as_before():
    with conferences.at_conference(conferences.Label("IPAC", "2025")):
        assert offline(BERG).category == "conference_unpublished"
    assert offline(BERG).category == "conference_unpublished"
    older = ("A. Alpha, “An overview”, in Proc. IPAC'23, Venice, Italy, May 2023, "
             "pp. 57-59. doi:10.18429/JACoW-IPAC2023-MOPA001")
    with conferences.at_conference(IPAC24):
        assert offline(older).category == "conference"


def test_in_proc_of_the_current_conference_is_this_conference_too():
    """Its proceedings are not out while it is edited: no "in Proc.", no pages."""
    text = ("A. Alpha, “Something new”, in Proc. 15th Int. Particle Accelerator Conf. "
            "(IPAC'24), Nashville, TN, USA, May 2024, paper MOPC12, pp. 100-103.")
    with conferences.at_conference(IPAC24):
        out = offline(text)
    assert out.category == "conference_current"
    assert "pp." not in out.text and out.text.endswith("paper MOPC12, this conference.")


def test_a_bib_entry_of_the_current_conference_becomes_thisevent():
    entry = (r"@inproceedings{berg, author={Berg, J. S.}, title={The hadron storage ring}, "
             r"booktitle={Proc. IPAC'24}, venue={Nashville, TN, USA}, eventdate={2024-05}, "
             r"pages={1-4}}")
    with conferences.at_conference(IPAC24):
        (result,) = bib.check_entries(entry, lookups=False, llm=False)
    assert result.after.startswith("@thisevent{berg,")
    (result,) = bib.check_entries(entry, lookups=False, llm=False)
    assert result.after.startswith("@inproceedings{berg,")


def test_the_conference_comes_from_the_setting_the_index_or_the_folders(tmp_path, monkeypatch):
    monkeypatch.delenv(conferences.CONFERENCE_ENV, raising=False)
    study = tmp_path / "IPAC24.study" / "MOPC67" / "original"
    study.mkdir(parents=True)
    assert conferences.conference_of(study) == IPAC24
    flat = tmp_path / "NAPAC2025" / "WEP01"
    flat.mkdir(parents=True)
    assert conferences.conference_of(flat) == conferences.Label("NAPAC", "2025")
    # A paper's own folder is never read: MOPAC01 would be "MOPAC'01".
    unnamed = tmp_path / "papers" / "MOPAC01"
    unnamed.mkdir(parents=True)
    assert conferences.conference_of(unnamed) is None
    (tmp_path / "papers" / "index.json").write_text(json.dumps({"conference": "LINAC'26"}))
    assert conferences.conference_of(unnamed) == conferences.Label("LINAC", "2026")
    monkeypatch.setenv(conferences.CONFERENCE_ENV, "HIAT'25")
    assert conferences.conference_of(unnamed) == conferences.Label("HIAT", "2025")


# ---------------------------------------------------------------------------
# Readings the shared bibliography caught (tests/test_shared_bibliography.py)
# ---------------------------------------------------------------------------

def test_a_book_edited_by_names_after_the_title_has_editors_not_missing_authors():
    out = offline("Beam Optics and Lattice Design, ed. By A. Lindqvist, B. Okonkwo, "
                  "Example Press, 2003.")
    assert out.category == "book"
    assert [n.family for n in out.ref.editors] == ["Lindqvist", "Okonkwo"]
    assert out.text == ("Beam Optics and Lattice Design, A. Lindqvist and B. Okonkwo, Eds. "
                        "Example Press, 2003.")
    assert "authors" not in out.missing
    out = offline("Beam Optics, edited by John Smith, Springer, Berlin, Germany, 2003.")
    assert out.text == "Beam Optics, J. Smith, Ed. Berlin, Germany: Springer, 2003."


def test_a_month_and_day_are_a_date_not_a_volume_and_page():
    out = offline('O. Nwachukwu, "Undulators for the upgrade, seminar, example laboratory, '
                  'september 19, 2018. https://example.org/seminars/2018-09-19.pdf"')
    assert "vol." not in (out.text or "") and out.ref.volume == ""


def test_a_place_before_a_quoted_title_is_a_place_and_is_named_when_left_out():
    out = offline('K. Dubois and Example National Laboratory, Example Town, CA (United States), '
                  '"Example light source II conceptual design report", 978, 2011. '
                  'doi:10.5555/example.0008')
    assert [n.plain() for n in out.ref.authors] == ["K. Dubois", "Example National Laboratory"]
    assert (out.ref.city, out.ref.state) == ("Example Town", "CA")
    assert "Town" not in (out.text or "")
    assert "city “Example Town”" in out.dropped and "state “CA”" in out.dropped


def test_the_damage_check_is_told_what_the_engine_changed_on_purpose():
    raw = ('I.-J. Ferreira, "Coherence properties of synchrotron radiation", '
           'Nucl. Instrum. Meth. Phys. Res. A, vol. 246, p. 71, 1986.')
    result = references.screen_reference(raw, offline=True)
    assert result.after and "Nucl. Instrum. Methods Phys. Res. A" in result.after
    assert ("Nucl. Instrum. Meth. Phys. Res. A", "Nucl. Instrum. Methods Phys. Res. A") in \
        result.declared["allowed_substitutions"]
    assert references.check_rewrite(raw, result.after, **result.declared).ok


# ---------------------------------------------------------------------------
# What the IPAC'24 comparison with the editors showed (IPAC24.study)
# ---------------------------------------------------------------------------

def plain(latex: str):
    """A \\bibitem body as the engine is given it: LaTeX made plain first."""
    return offline(references.latex_to_plain(latex))


BIBLIOGRAPHY = ("\\documentclass{jacow}\\begin{document}Text~\\cite{a,c}.\n"
                "\\begin{thebibliography}{9}\n"
                "\\bibitem{a}\nA.~Alpha, ``Interplay of space charge'', \\textit{Phys. Rev. "
                "Accel. Beams} 27, 064403, Mar. 2024. % JINST 9 (2014) T07002\n"
                "%\\bibitem{b}\n% B. Beta, ``An old draft'', Phys. Rev. Lett. 1, 1 (1990).\n"
                "\\bibitem{c}\nC.~Gamma, ``Another paper'', \\textit{Phys. Rev. Lett.} 114, "
                "050511, 2015.\n"
                "\\end{thebibliography}\n\\end{document}\n")


def test_a_commented_out_bibitem_is_no_reference_and_comments_are_never_printed(tmp_path):
    """244 proposals were for \\bibitems the author had commented out, and in 65
    references a comment ("% JINST …", a link) was printed in the rewrite."""
    from src.autofix.reference_edits import bibitem_rewrite_edits, bibitem_spans
    from src.parser.latex_parser import parse_latex
    tex = tmp_path / "p.tex"
    tex.write_text(BIBLIOGRAPHY, encoding="utf-8")
    assert [key for key, _, _ in bibitem_spans(BIBLIOGRAPHY)] == ["a", "c"]
    a = next(span for span in bibitem_spans(BIBLIOGRAPHY) if span[0] == "a")
    assert "An old draft" not in BIBLIOGRAPHY[a[1]:a[2]]       # ends where %\bibitem{b} begins
    edits, _ = bibitem_rewrite_edits(BIBLIOGRAPHY, parse_latex(tex), offline=True)
    assert len(edits) == 2 and not any("old draft" in e.before for e in edits)
    first = next(e for e in edits if "Alpha" in e.after)
    lines = [line.strip() for line in first.after.splitlines() if line.strip()]
    printed, comment = lines[0], lines[-1]
    assert "JINST" not in printed and "T07002" not in printed
    assert printed.endswith("p.~064403, Mar. 2024.")
    assert comment == "% JINST 9 (2014) T07002"                # kept, as written


INSPIRE_STYLE = (
    "\\begin{thebibliography}{9}\n"
    "\\bibitem{a}\n %\\cite{Alpha:2021}\n % \\bibitem{Alpha:2021}\n"
    "A.~Alpha \\textit{et al.},\n %B.~Beta, C.~Gamma,\n"
    "\\emph{A telescopic squeezing scheme},\n"
    "Phys. Rev. Accel. Beams \\textbf{24} (2021) no.2, 021002\n"
    "%6 citations counted in INSPIRE\n\n"
    " %\\cite{Delta:1968}\n\\bibitem{d}\nD.~Delta, \\emph{Calibration of the ISR}, 1968.\n"
    "\\end{thebibliography}\n")


def test_a_commented_bibitem_before_the_text_is_a_note_inside_the_reference():
    """MOPC16, WEPG28: INSPIRE writes %\\cite{key} and %\\bibitem{key} above the text,
    and the reference was lost (its text taken for the commented one's)."""
    from src.autofix.reference_edits import bibitem_spans
    spans = {key: INSPIRE_STYLE[start:end] for key, start, end in bibitem_spans(INSPIRE_STYLE)}
    assert list(spans) == ["a", "d"]
    assert "A telescopic squeezing scheme" in spans["a"] and "021002" in spans["a"]
    # a commented reference after the text still stays out of it (the test above)
    assert [key for key, _, _ in bibitem_spans(BIBLIOGRAPHY)] == ["a", "c"]


def test_the_list_latex_reads_is_found_past_a_commented_copy_and_without_its_end():
    """MOPC06, TUPC53: the template's thebibliography, commented out, above the
    author's own; WEPS82: no \\end{thebibliography}. Neither list was read."""
    from src.autofix.reference_edits import bibitem_spans
    live = ("\\bibitem{a}\nA.~Alpha, ``A paper'', \\textit{Phys. Rev. Lett.} 1, 1, 1990.\n"
            "\\bibitem{b}\nB.~Beta, ``Another'', \\textit{Phys. Rev. Lett.} 2, 2, 1991.\n")
    copy = ("%\\begin{thebibliography}{9}\n%\\bibitem{x}{X. Ray, ``Draft''}\n"
            "%\\end{thebibliography}\n\\begin{thebibliography}{9}\n" + live +
            "\\end{thebibliography}\n\\end{document}\n")
    unclosed = "\\begin{thebibliography}{9}\n" + live + "\n\\end{document}\n"
    for source in (copy, unclosed):
        spans = bibitem_spans(source)
        assert [key for key, _, _ in spans] == ["a", "b"]
        assert "\\end" not in source[spans[-1][1]:spans[-1][2]]


def test_the_parser_reads_a_list_without_its_end(tmp_path):
    from src.parser.latex_parser import parse_latex
    tex = tmp_path / "p.tex"
    tex.write_text("\\documentclass{jacow}\n\\begin{document}\nText \\cite{a}.\n"
                   "\\begin{thebibliography}{9}\n\\bibitem{a}\nA.~Alpha, ``A paper'', 1990.\n"
                   "\\end{document}\n", encoding="utf-8")
    assert [r.key for r in parse_latex(tex).references] == ["a"]


@pytest.mark.parametrize("closed", [False, True])
def test_a_list_without_its_end_is_named_and_its_entries_are_not_called_missing(tmp_path, closed):
    """WEPS82: the tool said "No \\bibitem entries found" and "\\cite{3ds} has no
    corresponding reference entry"; the real fault is the missing \\end{thebibliography}."""
    from src.checks.reference_checks import run_all
    from src.desk import plain
    from src.parser.latex_parser import parse_latex
    tex = tmp_path / "p.tex"
    tex.write_text("\\documentclass{jacow}\n\\begin{document}\nText \\cite{a}.\n"
                   "\\begin{thebibliography}{9}\n\\bibitem{a}\nA.~Alpha, ``A paper'', 1990.\n"
                   + ("\\end{thebibliography}\n" if closed else "")
                   + "\\end{document}\n", encoding="utf-8")
    paper = parse_latex(tex)
    run_all(paper)
    found = {f.check_id: f for f in paper.findings}
    assert "REF-NUM-01" not in found and "CITE-LINK-01" not in found
    if closed:
        assert "REF-SEC-02" not in found
    else:
        assert found["REF-SEC-02"].line == 4                 # the \begin{thebibliography} line
        assert "\\end{thebibliography}" in found["REF-SEC-02"].message
        assert plain.label("REF-SEC-02") == "Reference list is not closed"


def test_a_title_before_its_authors_keeps_the_authors():
    """TUPR12: "Title, D. Bowring et al., Phys. Rev. Accel. Beams…" lost its authors."""
    out = plain("\\textit{A prototype of a cooling cell for a collider}, A. B. Alpha et al., "
                "Phys. Rev. Accel. Beams, vol. 20, p. 123401, 2017.")
    assert out.category == "journal"
    assert out.text == ("A. B. Alpha et al., “A prototype of a cooling cell for a collider”, "
                        "Phys. Rev. Accel. Beams, vol. 20, p. 123401, 2017.")


@pytest.mark.parametrize("text", [
    # FRYD3 as written: a chapter number, a stray quote mark, the editors before the book
    'A. Alpha, "The first machines: X, Y and Z", Ch.2.1 in "\nB.~Beta and C.~Gamma, Eds. '
    '{\\it Goals For Accelerators in the Next Century}, New Jersey, USA: World Scientific, 2016.',
    # the publisher before the place
    'A. Alpha, "The first machines: X, Y and Z", in B. Beta and C. Gamma, Eds., {\\it Goals For '
    'Accelerators in the Next Century}, World Scientific, New Jersey, USA, 2016.',
    # "edited by" after the book
    'A. Alpha, "The first machines: X, Y and Z", in Goals For Accelerators in the Next Century, '
    'edited by B. Beta and C. Gamma, World Scientific, New Jersey, USA, 2016.',
])
def test_a_book_chapter_keeps_the_books_editors_wherever_they_are_written(text):
    out = plain(text)
    assert out.category == "book_chapter"
    assert [n.family for n in out.ref.editors] == ["Beta", "Gamma"]
    assert out.ref.book == "Goals For Accelerators in the Next Century"
    assert out.text.startswith("A. Alpha, “The first machines: X, Y and Z”, in Goals For "
                               "Accelerators in the Next Century, B. Beta and C. Gamma, Eds. ")
    assert out.text.endswith("World Scientific, 2016.")
    if "Ch.2.1" in text:
        assert "“Ch.2.1”" in out.dropped                      # named on the card


def test_a_city_written_st_is_a_city():
    out = offline("D. Delta, Accelerator Physics. St. Louis, MO, USA: Example Press, 2010.")
    assert (out.ref.book, out.ref.city, out.ref.state) == ("Accelerator Physics", "St. Louis", "MO")
    assert out.text == "D. Delta, Accelerator Physics. St. Louis, MO, USA: Example Press, 2010."


def test_a_stray_quote_mark_before_the_title_does_not_lose_the_authors():
    out = plain("O. Delta \\textit{et al.} `\\textquotedblleft{A new design}\\textquotedblright, "
                "presented at IPAC'23, Venice, Italy, May 2023, paper MOPL175.")
    assert out.text.startswith("O. Delta et al., “A new design”, presented at IPAC’23")


def test_a_misspelled_state_before_the_country_is_still_the_state():
    out = offline("N. Alpha, “A halo study”, presented at IPAC'24, Nashville, Tenessee, USA, "
                  "May 2024, paper TUCN1.")
    assert (out.ref.city, out.ref.state, out.ref.country) == ("Nashville", "TN", "USA")


# --- conferences written out: the style guide wants their month ------------

@pytest.mark.parametrize("name,year,label", [
    ("1991 IEEE Particle Accelerator Conf", "", "PAC’91"),
    ("Linac Conf.1981", "", "LINAC’81"),
    ("1997 PAC", "", "PAC’97"),
    ("EPAC (2000)", "", "EPAC’00"),
    ("eeFACT", "2016", "eeFACT’16"),
    ("2022 N. Amer. Part. Accel. Conf", "", "NAPAC’22"),
    ("2001 Particle Accelerator Conference (Cat. No.01CH37268)", "", "PAC’01"),
    ("10th Workshop on RF Superconductivity. 2001", "", "SRF’01"),
    ("16th IEEE Particle Accelerator Conference", "1995", "PAC’95"),
    ("IEEE International Conference on Robotics and Automation", "2016", None),
    ("2019 IEEE Power & Energy Society General Meeting (PESGM)", "", None),
])
def test_a_jacow_conference_written_out_is_known_by_its_label(name, year, label):
    found = conferences.label_from_name(name, year)
    assert (found.text if found else None) == label


def test_a_conference_written_out_gets_its_place_and_month_from_the_list(monkeypatch):
    """IPAC'24: the editors added the conference month to about 500 references; the
    style guide's layout has it ("…, Taipei, Taiwan, Jun. 2025, …")."""
    fake_registries(monkeypatch)
    monkeypatch.setattr(conferences, "venue", lambda label: {
        "city": "San Francisco", "state": "CA", "country": "USA", "month": "May"}
        if label.text == "PAC’91" else {})
    out = format_reference("A. Alpha, “A klystron”, in Proc. 1991 IEEE Particle Accelerator "
                           "Conf., pp. 1-4.", llm=False)
    assert out.text == ("A. Alpha, “A klystron”, in Proc. PAC’91, San Francisco, CA, USA, "
                        "May 1991, pp. 1-4.")


# --- "this conference" ------------------------------------------------------

PAPERS = (("TUPG44", "Chromaticity and Landau damping effects in the SLS 2.0 transverse "
                     "coupled bunch instability threshold", ("Alessandro Citterio", "B. Beta")),
          ("SUPC009", "First FCC-ee lattice design with nested magnets",
           ("Cristobal Garcia Jaimes", "Rogelio Tomas")),
          ("WEPR10", "First FCC-ee lattice designs with Nested Magnets",
           ("Léon van Riesen-Haupt", "Cristobal Garcia Jaimes")),
          ("TUPR56", "Solder joint cryogenic fatigue of the RHIC current leads",
           ("Francois Micolon",)),
          ("TUPR61", "Modification of an arc-cell vacuum system", ("Jing Kang",)))
NASHVILLE = {"city": "Nashville", "state": "TN", "country": "USA", "month": "May"}


@pytest.fixture
def at_ipac24(monkeypatch):
    fake_registries(monkeypatch)
    monkeypatch.setattr(conferences, "venue", lambda label: NASHVILLE
                        if label.text == "IPAC’24" else {"city": "Richmond", "state": "VA",
                                                         "country": "USA", "month": "May"}
                        if label.text == "IPAC’15" else {})
    with conferences.at_conference(IPAC24, PAPERS):
        yield


def test_this_conference_is_written_as_the_style_guide_shows(at_ipac24):
    """Appendix B [7]: "…, presented at IPAC’25, Taipei, Taiwan, Jun. 2025, paper MOAB01,
    this conference." — the label, place and month, and the paper ID from the
    conference's own list of papers."""
    out = format_reference("A. Citterio et al., “Chromaticity and Landau Damping effects in the "
                           "SLS 2.0 Transverse Coupled Bunch Instability Threshold”, this "
                           "conference", llm=False)
    assert out.text == ("A. Citterio et al., “Chromaticity and Landau damping effects in the SLS "
                        "2.0 transverse coupled bunch instability threshold”, presented at "
                        "IPAC’24, Nashville, TN, USA, May 2024, paper TUPG44, this conference.")
    assert "paper ID added from the conference's paper list: TUPG44" in out.changes


@pytest.mark.parametrize("words", ["These proceedings", "in this Proceedings",
                                   "Proc. of this conference", "this conference proceedings",
                                   "TUPG44, this conference", "Paper TUPG44, this conference"])
def test_the_ways_authors_say_this_conference(at_ipac24, words):
    out = format_reference("A. Citterio et al., “Chromaticity and Landau damping effects in the "
                           "SLS 2.0 transverse coupled bunch instability threshold”, " + words,
                           llm=False)
    assert out.category == "conference_current"
    assert out.text.endswith("Nashville, TN, USA, May 2024, paper TUPG44, this conference.")


def test_a_paper_id_is_the_proceedings_code_and_never_a_guess(at_ipac24):
    # SUPC009 is WEPR10 again, for the student poster session
    assert conferences.paper_code("First FCC-ee lattice design with nested magnets",
                                  "Garcia Jaimes") == "WEPR10"
    # a working title, or another first author, finds nothing
    assert conferences.paper_code("RHIC operation in 2023", "Alpha") == ""
    assert conferences.paper_code("Solder joint cryogenic fatigue of the RHIC current lead",
                                  "Nobody") == ""


def test_a_paper_id_that_is_another_papers_is_corrected(at_ipac24):
    out = format_reference("F. Micolon et al., “Solder joint cryogenic fatigue of the RHIC current "
                           "leads”, paper TUPR61, this conference.", llm=False)
    assert "paper TUPR56, this conference." in out.text
    assert "paper ID corrected from the conference's paper list: TUPR61 → TUPR56" in out.changes


def test_a_long_name_of_the_current_conference_is_this_conference(at_ipac24):
    out = format_reference('H. Witte et al., "Test magnet for the EIC rapid cycling synchrotron," '
                           "in 2024 15th International Particle Accelerator Conference (IPAC), "
                           "pp. TUPR45, 2024.", llm=False)
    assert out.text == ("H. Witte et al., “Test magnet for the EIC rapid cycling synchrotron”, "
                        "presented at IPAC’24, Nashville, TN, USA, May 2024, paper TUPR45, this "
                        "conference.")
    out = format_reference("L. Dyks et al., Characterisation of the optics of two beamlines in "
                           "the North Area, 15th International Particle Accelerator Conference "
                           "(2024)", llm=False)
    assert out.category == "conference_current" and "IPAC’24, Nashville" in out.text
    out = format_reference("L. Alpha et al., Relaxed insertion region optics and linear tuning "
                           "knobs, WEPR04, IPAC24, Nashville, TN, USA, 2024.", llm=False)
    assert out.text == ("L. Alpha et al., “Relaxed insertion region optics and linear tuning "
                        "knobs”, presented at IPAC’24, Nashville, TN, USA, May 2024, paper "
                        "WEPR04, this conference.")


def test_this_conference_copied_from_last_years_paper_is_last_years_proceedings(at_ipac24):
    out = format_reference("O. Delta et al., “A new design”, presented at IPAC’23, Venice, Italy, "
                           "May 2023, paper MOPL175, this conference.", llm=False)
    assert out.category == "conference"
    assert "this conference" not in out.text and "in Proc. IPAC’23" in out.text
    assert any("“this conference” removed: IPAC’23" in c for c in out.changes)


def test_a_label_whose_year_and_place_are_another_editions_is_corrected(at_ipac24):
    """"(IPAC’15), Nashville, USA, May 2024": IPAC’15 was in Richmond, IPAC’24 in Nashville."""
    out = format_reference('R. Dowd et al., "Conceptual design for a future light source", '
                           "presented at the 15th Int. Particle Accelerator Conf. (IPAC’15), "
                           "Nashville, USA, May 2024, paper TUPG09.", llm=False)
    assert out.text == ("R. Dowd et al., “Conceptual design for a future light source”, presented "
                        "at IPAC’24, Nashville, TN, USA, May 2024, paper TUPG09, this conference.")


def test_a_place_that_is_not_the_conferences_is_not_mixed_with_it(at_ipac24):
    out = format_reference("A. Alpha, “A paper”, presented at IPAC’15, Geneva, Switzerland, "
                           "May 2015, paper MOPA01.", llm=False)
    assert "VA" not in out.text and "Richmond" not in out.text
    assert any(p.code == "REF-PLACE" for p in out.problems)


# --- JACoW DOIs as each edition registered them -----------------------------

@pytest.mark.parametrize("right,written,shown", [
    ("10.18429/jacow-ipac2024-mopg12", "", "10.18429/JACoW-IPAC2024-MOPG12"),
    ("10.18429/jacow-eefact2016-ths2h3", "", "10.18429/JACoW-eeFACT2016-THS2H3"),
    ("10.18429/jacow-rupac2021-moy01", "10.18429/JACoW-RUPAC2021-MOY01",
     "10.18429/JACoW-RuPAC2021-MOY01"),
    ("10.18429/jacow-rupac2018-thpsc56", "10.18429/JACoW-RuPAC2018-THPSC56",
     "10.18429/JACoW-RUPAC2018-THPSC56"),
    ("10.18429/jacow-cyclotrons2022-frbo04", "", "10.18429/JACoW-CYCLOTRONS2022-FRBO04"),
    ("10.18429/jacow-cyclotrons2019-frb01", "", "10.18429/JACoW-Cyclotrons2019-FRB01"),
    # an edition not on record: the author's form, if it is one of the two
    ("10.18429/jacow-eefact2025-a01", "10.18429/JACoW-eeFACT2025-A01",
     "10.18429/JACoW-eeFACT2025-A01"),
])
def test_a_jacow_doi_is_written_as_jacow_registered_it(right, written, shown):
    assert registry.display(right, written) == shown
    assert conferences.Label("Cyclotrons", "2019").doi_id == "Cyclotrons2019"
    assert conferences.Label("IPAC", "2014").doi_id == "IPAC2014"


def test_a_jacow_doi_is_a_paper_in_jacow_proceedings_not_a_journal():
    out = offline("W. Alpha, “Status and prospects in fast beam-based feedbacks”, JACoW IPAC, "
                  "vol. 2022, pp. 3112-3317, 2022. doi:10.18429/JACoW-IPAC2022-FRIXGD1")
    assert out.category == "conference"
    assert out.text.startswith("W. Alpha, “Status and prospects in fast beam-based feedbacks”, "
                               "in Proc. IPAC’22, ")
    assert "JACoW IPAC" in out.dropped                        # named on the card


# ---------------------------------------------------------------------------
# What IPAC'24's editors corrected and the engine did not (general rules)
# ---------------------------------------------------------------------------

def test_a_reference_that_is_only_its_address_prints_it_once():
    out = offline("https://www.python.org/")
    assert out.text.count("python.org") == 1 and "title" in out.missing


IPAC23_JPCS = {"DOI": "10.1088/1742-6596/2687/5/052006", "type": "journal-article",
               "title": ["Novel multi-beam front end for LANSCE accelerator facility"],
               "author": [{"family": "Batygin", "given": "Y."}],
               "issued": {"date-parts": [[2024, 1, 1]]},
               "container-title": ["Journal of Physics: Conference Series"],
               "short-container-title": ["J. Phys.: Conf. Ser."], "volume": "2687", "issue": "5",
               "page": "052006"}


def test_the_dois_record_decides_a_journal_article_is_no_conference_paper(monkeypatch):
    # IPAC'23's papers are also in J. Phys.: Conf. Ser.: the author's DOI is the journal's,
    # so the paper is written as that article, never with JACoW's pages beside it
    jacow_copy = {"id": 1, "doi": "10.18429/JACoW-IPAC2023-TUPA001",
                  "name": "Y. Batygin et al., “Novel multi-beam front end for LANSCE "
                          "accelerator facility”, in <em>Proc. IPAC'23</em>, Venice, Italy, "
                          "May 2023, pp. 2212-2215."}
    fake_registries(monkeypatch, refdb=[jacow_copy],
                    crossref={IPAC23_JPCS["DOI"]: IPAC23_JPCS})
    monkeypatch.setattr(conferences, "venue", lambda label: {})
    out = format_reference("Y. Batygin et al., “Novel multi-beam front end for LANSCE accelerator "
                           "facility”, in Proc. IPAC’23, p. 052006, 2023. "
                           "doi:10.1088/1742-6596/2687/5/052006", llm=False)
    assert out.category == "journal"
    assert out.text == ("Y. Batygin et al., “Novel multi-beam front end for LANSCE accelerator "
                        "facility”, J. Phys.: Conf. Ser., vol. 2687, no. 5, p. 052006, Jan. 2024. "
                        "doi:10.1088/1742-6596/2687/5/052006")
    assert any(c.startswith("written as a journal article") for c in out.changes)


def test_a_record_that_is_not_surely_this_paper_changes_no_kind(monkeypatch):
    other = dict(IPAC23_JPCS, title=["Something else entirely about magnets and cryostats"])
    fake_registries(monkeypatch, crossref={other["DOI"]: other})
    monkeypatch.setattr(conferences, "venue", lambda label: {})
    out = format_reference("Y. Batygin et al., “Novel multi-beam front end for LANSCE accelerator "
                           "facility”, in Proc. IPAC’23, p. 052006, 2023. "
                           "doi:10.1088/1742-6596/2687/5/052006", llm=False)
    assert out.category == "conference"


PRAB = {"DOI": "10.1103/PhysRevAccelBeams.24.073401", "type": "journal-article",
        "title": ["Commissioning of the SLAC Linac Coherent Light Source II electron source"],
        "author": [{"family": "Zhou", "given": "F."}], "issued": {"date-parts": [[2021, 7]]},
        "container-title": ["Physical Review Accelerators and Beams"],
        "short-container-title": ["Phys. Rev. Accel. Beams"], "volume": "24",
        "article-number": "073401"}


def test_the_journal_is_the_dois_records_when_the_author_named_another(monkeypatch):
    fake_registries(monkeypatch, crossref={PRAB["DOI"]: PRAB})
    out = format_reference("F. Zhou et al., “Commissioning of the SLAC Linac Coherent Light Source "
                           "II electron source”, Phys. Rev. ST Accel. Beams, 24, 073401 (2021). "
                           "doi:10.1103/PhysRevAccelBeams.24.073401", llm=False)
    assert "Phys. Rev. Accel. Beams, vol. 24, p. 073401, Jul. 2021." in out.text
    assert any(c.startswith("journal corrected from the DOI's record") for c in out.changes)
    assert not any(c.startswith("journal abbreviated") for c in out.changes)
    # the same journal written another way is left as Annex C writes it
    same = format_reference("F. Zhou et al., “Commissioning of the SLAC Linac Coherent Light Source "
                            "II electron source”, Physical Review Accelerators and Beams, 24, "
                            "073401 (2021). doi:10.1103/PhysRevAccelBeams.24.073401", llm=False)
    assert not any(c.startswith("journal corrected") for c in same.changes)


def test_a_jacow_doi_writes_a_conference_name_by_its_label(monkeypatch):
    doi = "10.18429/JACoW-IPAC2024-MOPC01"
    fake_registries(monkeypatch, datacite={doi: {"attributes": {
        "doi": doi, "titles": [{"title": "Title of a paper"}], "creators": [{"familyName": "Alpha"}],
        "publicationYear": 2024, "types": {"resourceTypeGeneral": "ConferencePaper"}}}})
    monkeypatch.setattr(conferences, "venue", lambda label: {})
    out = format_reference("A. Alpha, “Title of a paper”, in Proc. Particle Accelerator Symposium, "
                           f"Nashville, TN, USA, 2024, pp. 1-4. doi:{doi}", llm=False)
    assert "in Proc. IPAC’24, Nashville" in out.text
    assert any("from the DOI" in c for c in out.changes)


@pytest.mark.parametrize("name, series", [
    ("International Particle Accelerators Conference", "IPAC"),
    ("13th Int. Particle Acc. Conf.", "IPAC"),
    ("Intl. Part. Accel. Conf.", "IPAC"),
    ("North American Particle Accelerator Conf.", "NAPAC"),
    ("Particle Acc. Conf.", "PAC"),
])
def test_a_conference_name_written_out_any_way_is_known(name, series):
    assert conferences.series_from_name(name) == series


@pytest.mark.parametrize("raw, expected", [
    ("T. Ohta, “Present Status and Future Plans of the SR Center in Ritsumeikan University”, AIP "
     "Conf. Proc. 902, pp. 7--10, (2007).",
     "T. Ohta, “Present status and future plans of the SR Center in Ritsumeikan University”, AIP "
     "Conf. Proc., vol. 902, pp. 7-10, 2007."),
    ("M. Lewitowicz et al. “The SPIRAL2 Project and experiments with high intensity rare isotope "
     "beams”, in J. Phys.:Conf. Ser. 312 052014.",
     "M. Lewitowicz et al., “The SPIRAL2 project and experiments with high intensity rare isotope "
     "beams”, J. Phys.: Conf. Ser., vol. 312, p. 052014."),
    ("F. Micolon et al. “Thermal engineering of the cryogenic beam position monitors for the EIC "
     "hadron storage ring” IOP Conf. Ser.: Mater. Sci. Eng. 1301 012152 (2024)",
     "F. Micolon et al., “Thermal engineering of the cryogenic beam position monitors for the EIC "
     "hadron storage ring”, IOP Conf. Ser.: Mater. Sci. Eng., vol. 1301, p. 012152, 2024."),
])
def test_proceedings_published_as_a_series_are_a_journal(raw, expected):
    assert offline(raw).text == expected


@pytest.mark.parametrize("raw, authors, title", [
    # a full name after names with initials starts the title
    ("J. Blanco Sancho, Machine Protection and High Energy Density States in Matter for High "
     "Energy Hadron Accelerators, Ph.D. Thesis. 2014.", ["J. Blanco Sancho"],
     "Machine protection and high energy density states in matter for high energy hadron "
     "accelerators"),
    # "and … and", then a full stop and the title
    ("T. Hellert, P. Amstutz, and C. Steier, and M. Venturini. Toolkit for simulated commissioning "
     "of storage-ring light sources. Phys. Rev. Accel. Beams, vol. 22, p. 100702, 2019.",
     ["T. Hellert", "P. Amstutz", "C. Steier", "M. Venturini"],
     "Toolkit for simulated commissioning of storage-ring light sources"),
    # "&" before the last name
    ("S. D. Walker, L. J. Nevay, W. Shields & S. T. Boogert, Pyg4ometry: A Python library for "
     "radiation transport geometries, Comput. Phys. Commun., vol. 272, p. 108228, 2022.",
     ["S. D. Walker", "L. J. Nevay", "W. Shields", "S. T. Boogert"],
     "Pyg4ometry: A Python library for radiation transport geometries"),
    # family name first, given names after, every author
    ("Carlsten, Bruce E. and Russell, Steven J. Subpicosecond compression of electron bunches "
     "with a magnetic chicane. Phys. Rev. E, vol. 53, pp. R2072-R2075, 1996.",
     ["B. E. Carlsten", "S. J. Russell"],
     "Subpicosecond compression of electron bunches with a magnetic chicane"),
    # IOP / Harvard: family name and bare initials, the year after the names
    ("Rose J, Brennan J, Campbell A, Pirkl W and Ratti A 2001 RHIC 28 MHz accelerating cavity "
     "system. In: Proceedings of the 2001 Particle Accelerator Conference, pp. 840-842.",
     ["J. Rose", "J. Brennan", "A. Campbell", "W. Pirkl", "A. Ratti"],
     "RHIC 28 MHz accelerating cavity system"),
    # GB/T 7714: "Title[J]. Journal, year, volume(issue): pages"
    ("Hafez H A, Chai X, Ibrahim A, et al. Intense terahertz radiation and their applications[J]. "
     "Journal of Optics, 2016, 18(9): 093004.", ["H. A. Hafez", "X. Chai", "A. Ibrahim"],
     "Intense terahertz radiation and their applications"),
    # an unquoted title before a journal and its bare numbers
    ("T. Persson, R. Tomás, Improved control of the betatron coupling in the Large Hadron "
     "Collider, Phys. Rev. ST Accel. Beams 17, 051004 (2014).", ["T. Persson", "R. Tomás"],
     "Improved control of the betatron coupling in the Large Hadron Collider"),
    # the list number before a quoted title is no part of the authors
    ("[29]\tC.-D. Oyelowo, \"Characteristics of synchrotron radiation\", Phys. Rev., vol. 184, "
     "pp. 565-632, 1989.", ["C.-D. Oyelowo"], "Characteristics of synchrotron radiation"),
])
def test_author_lists_and_titles_written_without_quotes(raw, authors, title):
    out = offline(raw)
    assert [n.plain() for n in out.ref.authors] == authors
    assert out.ref.title == title


@pytest.mark.parametrize("segment, names", [
    ("Wang, Na; Zhang, Yuan; Yu, ChengHui; Xu, gang", ["N. Wang", "Y. Zhang", "C. Yu", "G. Xu"]),
    ("T. Fujita1, M. Masaki1, S. Takano", ["T. Fujita", "M. Masaki", "S. Takano"]),
    ("Rose J, Brennan J, Campbell A", ["J. Rose", "J. Brennan", "A. Campbell"]),
    ("Zampetakis, M., Antoniou, F.", ["M. Zampetakis", "F. Antoniou"]),
])
def test_more_ways_of_writing_an_author_list(segment, names):
    from src.annexb.names import parse_authors
    assert [n.plain() for n in parse_authors(segment)[0]] == names


@pytest.mark.parametrize("raw, journal, volume, pages", [
    ("E. Wang et al., \"Long lifetime of bialkali photocathodes\", Sci Rep 11, 4477 (2021)",
     "Sci. Rep.", "11", "4477"),
    ("B. V. Chirikov, A universal instability of many-dimensional oscillator systems, Phys. Rep. "
     "52, 263 (1979)", "Phys. Rep.", "52", "263"),
])
def test_a_journal_named_reports_is_no_report(raw, journal, volume, pages):
    out = offline(raw)
    assert (out.category, out.ref.journal, out.ref.volume, out.ref.pages) == \
        ("journal", journal, volume, pages)


def test_a_volume_or_year_written_into_the_journals_name_is_taken_out():
    p, out = build("R. W. Assmann et al., \"EuPRAXIA design report\", European Physical Journal "
                   "Special Topics 229, pp 3675-4284 (2020).", online=False, record_type="journal-article")
    out = finish(p, out)
    assert (out.ref.journal, out.ref.volume) == ("Eur. Phys. J. Spec. Top.", "229")
    out = offline("B. E. Carlsten, “Subpicosecond compression”, Phys. Rev. E.1996, vol. 53, "
                  "pp. 1-2.")
    assert (out.ref.journal, out.ref.year) == ("Phys. Rev. E", "1996")


@pytest.mark.parametrize("raw, journal, title", [
    # a journal written in full right after the authors, no title
    ("E. D. Courant and H. S. Snyder, Annals of Physics 3, 1 (1958).", "Annals of Physics", ""),
    ("D. Turaev, Nonlinearity 16, 123 (2002).", "Nonlinearity", ""),
    ("L. J. Nevay et al., Computer Physics Communications, vol. 252, pp. 107200, 2020.",
     "Computer Physics Communications", ""),
    # a title with a comma in it before the journal and its numbers
    ("A. Giribono et al., Dynamics studies of high brightness electron beams in a normal "
     "conducting, high repetition rate C-band injector. Phys. Rev. Accel. Beams 26, 083402",
     "Phys. Rev. Accel. Beams", "Dynamics studies of high brightness electron beams in a normal "
     "conducting, high repetition rate C-band injector"),
    # BibTeX's "plain" layout, \newblock and all: "Title. Journal, vol:pages, year"
    ("K. Y. Ng, Wake Fields in a Dielectric-lined Waveguide. Phys. Rev. D., 42:1819–1828, 1990.",
     "Phys. Rev. D", "Wake fields in a dielectric-lined waveguide"),
    # the journal's name in full after the title's full stop
    ("W. Bergan et al., Limit on the anisotropy of the one-way maximum attainable speed of the "
     "electron. Physical Review D 101, 032004 (2020).", "Physical Review D",
     "Limit on the anisotropy of the one-way maximum attainable speed of the electron"),
    # a journal's name in full after a comma, ending in a word that is a journal too
    ("G. A. Greene and C. C. Finfrock, Vaporization of tungsten in flowing steam at high "
     "temperatures, Experimental Thermal and Fluid Science, 25:87–99, 2001.",
     "Experimental Thermal and Fluid Science",
     "Vaporization of tungsten in flowing steam at high temperatures"),
    ("L. Lannelongue et al., GREENER principles for environmentally sustainable computational "
     "science, Nature Computational Science, vol. 3, pp. 514–521, 2023.",
     "Nature Computational Science",
     "GREENER principles for environmentally sustainable computational science"),
    ("S. Hosokawa et al., Absolute detection efficiencies of a microchannel plate detector for "
     "0.5–5 keV neutrals, Review of Scientific Instruments, 81(6), 063301, Jun. 2010.",
     "Rev. Sci. Instrum",
     "Absolute detection efficiencies of a microchannel plate detector for 0.5–5 keV neutrals"),
])
def test_a_journal_named_after_the_authors_or_after_a_title(raw, journal, title):
    out = offline(raw)
    assert out.category == "journal"
    assert journal in (out.ref.journal_written.rstrip("."), out.ref.journal.rstrip("."))
    assert out.ref.title.lower() == title.lower()


@pytest.mark.parametrize("raw, authors", [
    ("D.Z. Khan and Tor O. Raubenheimer, Approximated expressions for the coherent synchrotron "
     "radiation effect, Phys. Rev. Accel. Beams 24, 080701 (2021).",
     ["D. Z. Khan", "T. O. Raubenheimer"]),
    # a journal is no author
    ("S. Fahy, C. Kittel, S. G. Louie, Am. J. Phys. 56, 989–992 (1988)",
     ["S. Fahy", "C. Kittel", "S. G. Louie"]),
    ("J. Qiang, M. A. Furman, R. D. Ryne, J. Comp. Phys., vol. 198, p. 278 (2004).",
     ["J. Qiang", "M. A. Furman", "R. D. Ryne"]),
    # "Name. et.al. Title"
    ("W.C. Fang, X.X. Huang, J.H. Tan. et.al. Proton linac-based therapy facility for ultra-high "
     "dose rate (FLASH) treatment. NUCL SCI TECH 32, 34 (2021).",
     ["W. C. Fang", "X. X. Huang", "J. H. Tan"]),
    # a title of capitalised words after names with initials is no name
    ("S. Hochreiter and J. Schmidhuber, Long Short-Term Memory. Neural Comput, 9 (8): 1735–1780 "
     "(1997).", ["S. Hochreiter", "J. Schmidhuber"]),
    # a title ending in an acronym is no "Alpha AT"
    ("J. Jowett, Feasibility of a monochromator scheme in LEP, LEP Note 544, 1985",
     ["J. Jowett"]),
])
def test_names_and_what_is_not_a_name(raw, authors):
    assert [n.plain() for n in offline(raw).ref.authors] == authors


def test_a_report_with_authors_keeps_them_without_quotes():
    out = offline("S. Zhang and M. Blaskiewicz, Recombination monitor, Report No. C-A/AP/582 "
                  "(2017).")
    assert out.category == "report"
    assert out.text.startswith("S. Zhang and M. Blaskiewicz, “Recombination monitor”, Rep. "
                               "C-A/AP/582")


def test_a_web_page_whose_address_comes_first_keeps_its_name():
    out = offline("www.k-wave.org. (n.d.). k-Wave: A MATLAB toolbox for the time domain "
                  "simulation of acoustic wave fields, http://www.k-wave.org")
    assert out.text.startswith("k-Wave: A MATLAB toolbox for the time domain simulation")


def test_journal_numbers_without_a_page_and_with_a_full_stop_in_them():
    out = offline("L. Guo et al., “Rugged bialkali photocathodes”, Sci. Rep. 13 (2023)")
    assert (out.category, out.ref.journal, out.ref.volume, out.ref.year) == \
        ("journal", "Sci. Rep.", "13", "2023")
    out = offline("A. Klett, “A dose meter for pulsed neutron fields”, Radiation Measurements "
                  "45.10, pp. 1242–1244. 2010")
    assert out.ref.volume != "10"


def test_a_series_name_and_a_bare_page_after_its_volume():
    out = offline("G. Rouleau, et al, H- Ion Source Development for the LANSCE Accelerator "
                  "Systems, AIP Conf Proc 1097, 161, Aix-en-Provence (France), 2009.")
    assert (out.ref.journal, out.ref.volume, out.ref.pages) == ("AIP Conf. Proc.", "1097", "161")


def test_a_jacow_doi_makes_a_series_paper_a_jacow_conference_paper():
    out = offline("N. Karastathis et al., Monitoring and Modeling of the LHC Luminosity Evolution "
                  "in 2017, J. Phys. Conf. Ser. 1067 (2018) no.2, 022006 "
                  "doi:10.18429/JACoW-IPAC2018-MOPMF052")
    assert out.category == "conference"
    assert "IPAC’18" in out.text


def test_a_journal_name_from_a_record_as_appendix_b_prints_it():
    from src.annexb.complete import _record_name, _with_section
    assert _record_name(["Journal of Vacuum Science &amp; Technology B"]) == \
        "Journal of Vacuum Science & Technology B"
    assert _record_name(["Int. J. Radiat. Oncol.*Biol.*Phys."]) == \
        "Int. J. Radiat. Oncol. Biol. Phys."
    assert _record_name(["Journal of large-scale research facilities JLSRF"]) == \
        "Journal of large-scale research facilities"
    # the author's journal, with the record's section or subtitle left off, is the same one
    assert _with_section("Appl. Phys. B", "Appl. Phys. B: Lasers Opt.")
    assert _with_section("Chaos", "Chaos: An Interdisciplinary Journal of Nonlinear Science")
    assert _with_section("PoS", "Proceedings of … — PoS(EPS-HEP2023)")
    assert not _with_section("Phys. Rev.", "Phys. Rev. Accel. Beams")


def test_another_journal_of_a_family_is_no_typo():
    assert journals.abbreviate("The European Physical Journal Plus", online=False)[0] != \
        "Eur. Phys. J. D"


@pytest.mark.parametrize("raw, journal", [
    ("C.C. Kuo et al., Commissioning of the Taiwan Photon Source, in Proceedings of International "
     "Particle Accelerator Conference, Richmond, U.S.A., 2015, pp. 1314–1318.", ""),
    ("Y. Morita et al., Proc. 14th Int. Workshop on SRF, Berlin, Germany, 236 (2009).", ""),
])
def test_a_place_before_a_year_or_a_page_is_no_journal(raw, journal):
    out = offline(raw)
    assert out.category == "conference"
    assert out.ref.journal_written == journal and not out.ref.volume


def test_the_year_after_the_authors_harvard_and_iop():
    out = offline("S. Peggs et al, 2023. HSR transition jump optics in the September 2022 layout, "
                  "EIC note EIC-ADD-TN-41.")
    assert out.ref.year == "2023"
    assert out.ref.title == "HSR transition jump optics in the September 2022 layout"
    assert out.category == "report" and "Rep. EIC-ADD-TN-41" in out.text
    out = offline("F. Metzger et al. 2024 J. Phys.: Conf. Ser. 2687 052023.")
    assert [n.plain() for n in out.ref.authors] == ["F. Metzger"] and out.ref.et_al
    assert out.text == "F. Metzger et al., J. Phys.: Conf. Ser., vol. 2687, p. 052023, 2024."


def test_a_report_number_alone_ends_the_title():
    out = offline("S. Peggs, 1988. Hamiltonian Theory of the E778 Nonlinear Dynamics Experiment, "
                  "SSC-175; CERN 88-04; ICFA Lugano workshop.")
    assert out.ref.title.lower() == "hamiltonian theory of the e778 nonlinear dynamics experiment"
    assert "Rep. SSC-175" in out.text


def test_two_single_quote_marks_close_a_title_and_a_paper_id_after_a_bare_label():
    out = offline("P. Thieberger et al. “Recent triplet vibration studies in RHIC’’ Proc. IPAC10 "
                  "paper MOPEC028")
    assert out.ref.title == "Recent triplet vibration studies in RHIC"
    assert out.ref.paper_id == "MOPEC028"
    assert "““" not in out.text and "’’" not in out.text


def test_a_record_with_broken_characters_in_its_names_gives_no_names():
    from src.annexb.conferences import _parse_refdb
    paper = _parse_refdb("L. Ducimeti?¿re, B. Goddard, and M. Vogt, “Expected performance of the "
                         "LHC injection”, in <em>Proc. 9th European Particle Accelerator Conf. (EPAC’04)</em>, Lucerne, Switzerland, Jul. "
                         "2004, paper MOPLT020, pp. 1-3.", "")
    assert paper is not None and paper.authors == []
    paper = _parse_refdb("B. Goddard and M. Vogt, “Expected performance of the LHC injection”, in "
                         "<em>Proc. 9th European Particle Accelerator Conf. (EPAC’04)</em>, Lucerne, Switzerland, "
                         "Jul. 2004, pp. 1-3.", "")
    assert paper is not None and paper.authors == ["B. Goddard", "M. Vogt"]


def test_a_records_journal_is_its_first_container_title():
    from src.annexb.complete import _record_name
    assert _record_name(["AIP Conference Proceedings", "SEVENTH INTERNATIONAL SYMPOSIUM ON "
                         "NEGATIVE IONS, BEAMS AND SOURCES (NIBS 2020)"]) == "AIP Conference Proceedings"


def test_a_confirmed_jacow_doi_corrects_the_label_beside_it(monkeypatch):
    """IPAC'24's editors: "in Proceedings of the IPAC’07, Busan, Korea, 2016" with the DOI
    10.18429/JACoW-IPAC2016-TUOAA03 is IPAC’16 (there was no IPAC’07)."""
    from src.annexb.complete import _label_by_doi
    from src.annexb.model import Outcome, Ref
    monkeypatch.setattr(conferences, "venue", lambda label: {
        "city": "Busan", "country": "Korea", "month": "May"} if label.text == "IPAC’16" else {})
    r = Ref(category="conference")
    r.put("doi", "10.18429/JACoW-IPAC2016-TUOAA03", "refs.jacow.org")
    r.put("city", "Busan", "text")
    r.put("country", "Korea", "text")
    r.put("month", "Jun.", "text")
    out = Outcome("", r)
    label = _label_by_doi(r, out, conferences.Label("IPAC", "2007"), None)
    assert label.text == "IPAC’16" and r.conference == "IPAC’16"
    assert (r.city, r.country, r.month) == ("Busan", "Korea", "")      # the place was right
    assert "conference corrected from the DOI: IPAC’07 → IPAC’16" in out.changes
    # the author's own DOI, not confirmed by any record, corrects nothing
    r = Ref(category="conference")
    r.put("doi", "10.18429/JACoW-IPAC2016-TUOAA03", "text")
    assert _label_by_doi(r, Outcome("", r), conferences.Label("IPAC", "2015"),
                         None).text == "IPAC’15"


@pytest.mark.parametrize("container, kept", [
    ("AIP Conference Proceedings", False),
    ("Proceedings of the 1999 Particle Accelerator Conference (Cat. No.99CH36366)", True)])
def test_a_found_doi_of_another_publication_of_a_jacow_paper_is_left_out(monkeypatch, container,
                                                                          kept):
    from src.annexb import complete
    from src.annexb.model import Outcome, Ref
    monkeypatch.setattr(complete, "crossref_message", lambda doi: {"container-title": [container]})
    label = conferences.Label("LINAC", "2002") if not kept else conferences.Label("PAC", "1999")
    r = Ref(category="conference")
    r.put("doi", "10.1063/1.1472000", "Crossref")
    complete._doi_of_another_publication(r, Outcome("", r), label)
    assert bool(r.doi) == kept
    r.put("doi", "10.1063/1.1472000", "text")               # the author's own: the check's
    complete._doi_of_another_publication(r, Outcome("", r), conferences.Label("LINAC", "2002"))
    assert r.doi



# --- the entry type is the author's word: the fields and the records decide ----

def _entry(text: str):
    return bib.parse_bib(text)[0]


@pytest.mark.parametrize("text, kind, doubtful", [
    # Google Scholar's way of exporting a JACoW paper
    ("@article{a, title={T}, journal={JACoW SRF}, volume={2021}, pages={893--898}, year={2022}}",
     "conference", False),
    ("@article{a, title={T}, journal={Proceedings of IPAC'18, Vancouver, Canada}, year={2018}}",
     "conference", False),
    ("@article{a, title={T}, journal={IEEE Nuclear Science Symposium Conference Record}}",
     "conference", False),
    ("@article{a, title={T}, booktitle={Proc. LINAC}, year={2016}}", "conference", False),
    # journals and series, whatever their names
    ("@article{a, title={T}, journal={Proceedings of the IEEE}, volume={90}}", "", False),
    ("@article{a, title={T}, journal={AIP Conf. Proc.}, volume={1234}}", "", False),
    ("@article{a, title={T}, journal={J. Phys.: Conf. Ser.}, volume={2687}}", "", False),
    ("@article{a, title={T}, journal={Proc. SPIE}, volume={5}}", "", False),
    ("@article{a, title={T}, journal={Phys. Rev. Accel. Beams}, volume={22}}", "", False),
    # no journal, or a place or an institution for one: the records decide
    ("@article{a, title={T}, author={Alpha, A.}, year={2010}}", "", True),
    ("@article{a, title={T}, journal={CERN, Geneva}, year={2013}}", "", True),
    ("@article{a, title={T}, journal={LHC Project Note 371, CERN}}", "", True),
    # a journal in a conference's place
    ("@inproceedings{a, title={T}, booktitle={Journal of Physics: Conference Series}, "
     "volume={2420}}", "journal", False),
    ("@inproceedings{a, title={T}, journal={Radiation Protection Dosimetry}, volume={1}}",
     "journal", False),
    # not journals: an acronym, a JACoW series, a series of proceedings
    ("@inproceedings{a, title={T}, booktitle={ICML}, volume={2}}", "", False),
    ("@inproceedings{a, title={T}, booktitle={Proc. Of FEL}, volume={2}}", "", False),
    ("@inproceedings{a, title={T}, booktitle={Proc. SPIE}, volume={2}}", "", False),
    # a book in a series is a book; a report with a journal, volume and pages an article
    ("@book{a, title={T}, journal={Springer Tracts in Modern Physics}, volume={270}}", "", False),
    ("@techreport{a, title={T}, journal={Physica B}, volume={326}, pages={189--195}}",
     "journal", False),
])
def test_the_fields_decide_the_kind_not_the_entry_type(text, kind, doubtful):
    e = _entry(text)
    found, why, unsure = bib.kind_by_fields(e, bib._TYPE_KIND[e.type])
    assert (found, unsure) == (kind, doubtful), why


def test_a_jacow_paper_exported_as_an_article_is_written_as_the_conference_paper():
    r = bib.to_ref(_entry(
        "@article{cite2, title={JACOW: Synthesis of Nb and Alternative Superconducting Film to "
        "Nb for SRF Cavity as Single Layer}, author={Valizadeh, Reza and others}, journal={JACoW "
        "SRF}, volume={2021}, pages={893--898}, year={2022}}"))
    assert r.category == "conference" and r.conference == "SRF’21"
    assert not r.volume and not r.journal_written                 # the year is no volume
    assert r.title.startswith("Synthesis of Nb")                  # no "JACOW:" before it
    assert r.source["category"].startswith("fields: journal = {JACoW SRF}")


def test_an_article_whose_journal_is_a_place_is_doubtful_and_kept_as_written():
    text = ("@article{cite8, title={Nb Coatings for superconducting RF applications by HiPIMS}, "
            "author={Terenziani, G and Calatroni, S and Ehiasarian, AP}, journal={CERN, Geneva}, "
            "year={2013}}")
    res = bib.check_entries(text, lookups=False)[0]
    assert res.outcome.category == "journal"
    assert any(p.code == "BIB-TYPE" and "names no journal" in p.message
               for p in res.outcome.problems)
    assert "CERN, Geneva" in res.expected                         # not abbreviated as a journal


def _paper(title, authors, label, paper_id, year):
    return conferences.Paper(title=title, authors=authors, label=conferences.Label(*label),
                             paper_id=paper_id, year=year)


def test_a_doubtful_entry_found_in_refs_jacow_org_is_a_conference_paper(monkeypatch):
    from src.annexb.complete import kind_by_search
    from src.annexb.model import Outcome
    found = _paper("Superconducting sputtered Nb/Cu QWR for the HIE-ISOLDE project at CERN",
                   ["R. E. Laxdal", "S. Calatroni"], ("LINAC", "2010"), "THP033", "2010")
    monkeypatch.setattr(conferences, "find_paper", lambda title, *a, **k: found)
    monkeypatch.setattr(conferences, "refdb_search", lambda q, *a, **k: [found])
    r = bib.to_ref(_entry("@article{cite5, title={Superconducting sputtered Nb/Cu QWR for the "
                          "HIE-ISOLDE project at CERN}, author={Calatroni, S and Laxdal, RE}, "
                          "year={2010}}"))
    out = Outcome("", r)
    kind_by_search(r, out, "article")
    assert r.category == "conference" and r.conference == "LINAC’10"
    assert any("refs.jacow.org has it as LINAC’10 paper THP033" in c for c in out.changes)


def test_a_doubtful_entry_with_a_near_jacow_paper_by_its_authors_names_it(monkeypatch):
    from src.annexb.complete import kind_by_search
    from src.annexb.model import Outcome
    near = _paper("Nb Coating Developments with HIPIMS for SRF Applications",
                  ["G. Terenziani", "S. Calatroni"], ("SRF", "2013"), "TUP078", "2013")
    monkeypatch.setattr(conferences, "find_paper", lambda title, *a, **k: None)
    monkeypatch.setattr(conferences, "refdb_search", lambda q, *a, **k: [near])
    r = bib.to_ref(_entry("@article{cite8, title={Nb Coatings for superconducting RF "
                          "applications by HiPIMS}, author={Terenziani, G and Calatroni, S}, "
                          "journal={CERN, Geneva}, year={2013}}"))
    out = Outcome("", r)
    kind_by_search(r, out, "article")
    assert r.category == "journal"                                # nothing sure: as written
    problem = next(p for p in out.problems if p.code == "BIB-TYPE")
    assert "Possibly the SRF’13 paper TUP078" in problem.message
