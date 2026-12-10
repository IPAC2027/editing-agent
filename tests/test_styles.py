"""References in another citation style (APA, Harvard, MLA, Chicago, Vancouver, GB/T 7714),
journal layouts written without "vol." and "pp.", and the guard on the model's reading."""

from __future__ import annotations

import json

import pytest

from src.annexb.engine import build, format_reference, model_loses
from src.annexb.styles import restyle


def _read(text: str):
    return build(text, online=False)[1]


@pytest.mark.parametrize("text, style, authors, title, journal, volume, issue, pages, year", [
    ("Alpha, Y., Beta, K. I., & Gamma, M. (2003). Present status of the vacuum system. Journal "
     "of Vacuum Science & Technology A, 21(4), 1436–1441.", "APA",
     ["Y. Alpha", "K. I. Beta", "M. Gamma"], "Present status of the vacuum system",
     "Journal of Vacuum Science & Technology A", "21", "4", "1436-1441", "2003"),
    ("Alpha, J.C. and Beta, R.F., 1961. Recent advances in high power microwave electron "
     "accelerators. Nuclear Instruments and Methods, 11, pp.126-135.", "Harvard",
     ["J. C. Alpha", "R. F. Beta"], "Recent advances in high power microwave electron accelerators",
     "Nuclear Instruments and Methods", "11", "", "126-135", "1961"),
    ("Alpha, E., 1987. The development of the electron microscope. Reviews of modern physics, "
     "59(3), p.627.", "Harvard", ["E. Alpha"], "The development of the electron microscope",
     "Reviews of modern physics", "59", "3", "627", "1987"),
    ("Alpha, Sébastien, et al. \"Femtosecond x rays from laser-plasma accelerators.\" Reviews of "
     "Modern Physics 85.1 (2013): 1.", "MLA", ["S. Alpha"],
     "Femtosecond x rays from laser-plasma accelerators", "Reviews of Modern Physics", "85", "1",
     "1", "2013"),
    ("Alpha, Jinyu, Paul Beta, and Yi Gamma. \"Neural network-based optimization algorithm for "
     "beam dynamics.\" Physical Review Accelerators and Beams 23.8 (2020): 081601.", "MLA",
     ["J. Alpha", "P. Beta", "Y. Gamma"],
     "Neural network-based optimization algorithm for beam dynamics",
     "Physical Review Accelerators and Beams", "23", "8", "081601", "2020"),
    ("Alpha, K. \"Some basic features of the beam emittance.\" Physical Review Special "
     "Topics-Accelerators and Beams 6, no. 3 (2003): 034202.", "Chicago", ["K. Alpha"],
     "Some basic features of the beam emittance",
     "Physical Review Special Topics-Accelerators and Beams", "6", "3", "034202", "2003"),
    ("Alpha MC, Beta JH, Gamma CL. Biological benefits of ultrahigh dose rate radiotherapy: "
     "sleeping beauty awoken. Clin Oncol. 2019;31:407-415.", "Vancouver",
     ["M. C. Alpha", "J. H. Beta", "C. L. Gamma"],
     "Biological benefits of ultrahigh dose rate radiotherapy: sleeping beauty awoken",
     "Clin Oncol.", "31", "", "407-415", "2019"),
    ("Alpha D, Beta C. Optical artefact characterization in volumetric scintillation dosimetry. "
     "Phys Med Biol. 2014 Jan 6;59(1):23-42. doi.org/10.1088/0031-9155/59/1/23", "Vancouver",
     ["D. Alpha", "C. Beta"],
     "Optical artefact characterization in volumetric scintillation dosimetry",
     "Phys Med Biol.", "59", "1", "23-42", "2014"),
    ("Alpha S, Beta M. Simulation of the beam halo[J]. Particles, 2018, 1(1): 267-278.",
     "GB/T 7714", ["S. Alpha", "M. Beta"], "Simulation of the beam halo", "Particles", "1", "1",
     "267-278", "2018"),
])
def test_a_reference_in_another_style_is_read(text, style, authors, title, journal, volume,
                                              issue, pages, year):
    assert (restyle(text) or ("", ""))[1] == style
    out = _read(text)
    r = out.ref
    assert out.category == "journal"
    assert [a.plain() for a in r.authors] == authors
    assert r.title.lower() == title.lower()
    assert r.journal_written.rstrip(".") == journal.rstrip(".")
    assert (r.volume, r.issue, r.pages, r.year) == (volume, issue, pages, year)
    assert out.original == text                    # what the editor is shown is the author's
    assert f"read as a reference in {style} style" in out.changes


def test_an_apa_ellipsis_is_et_al_and_a_book_keeps_its_words():
    out = _read("Alpha, C. K., Beta, C. C., Gamma, C., … & Delta, B. Y. (2017). Replacement of "
                "the bending chamber with an on-site cutting method. Vacuum, 143, 229–235.")
    assert out.category == "journal" and out.ref.et_al and len(out.ref.authors) == 3
    assert (out.ref.volume, out.ref.pages) == ("143", "229-235")
    # no journal after the title: the words stay for the parser, the year at the end
    text, style = restyle("Alpha, F. (2023). High-performance accelerator modeling. Springer.")
    assert text == "F. Alpha, “High-performance accelerator modeling”, Springer, 2023."
    assert style == "APA"


def test_a_reference_the_parser_reads_is_not_restyled():
    text = ("A. Alpha and B. Beta, “Title of a paper in a journal”, Phys. Rev. Accel. Beams, "
            "vol. 20, p. 054402, 2017.")
    out = _read(text)
    assert out.category == "journal" and not any("read as a reference" in c for c in out.changes)
    assert restyle(text) is None
    assert restyle("ANSYS, Inc., Fluent theory guide, 15th edition, 2013.") is None


@pytest.mark.parametrize("text, journal, volume, issue, pages, year", [
    # the volume alone before "p."
    ("K. Alpha et al., “Design of beam optics for the collider rings”, Phys. Rev. Accel. Beams "
     "19, p. 111005, 2016.", "Phys. Rev. Accel. Beams", "19", "", "111005", "2016"),
    # the volume and an article number, a space between
    ("K. Alpha, \"Physics of beam self-modulation in plasma wakefield accelerators\", Phys. "
     "Plasmas 22 103110, 2015", "Phys. Plasmas", "22", "", "103110", "2015"),
    # a volume and a year, no page
    ("A. Alpha, et al., Dynamics studies of high brightness electron beams in a C-band "
     "injector, Phys. Rev. Accel. Beams 26, (2023).", "Phys. Rev. Accel. Beams", "26", "", "",
     "2023"),
    # the series letter on the volume
    ("H. Alpha, S. Beta, G. Gamma, “Control of the bunch length on an electron storage ring”, "
     "Nucl. Instrum. Methods Phys. Res. A329, 29, 1993.", "Nucl. Instrum. Methods Phys. Res. A",
     "329", "", "29", "1993"),
    # the year in brackets before the volume
    ("Y. M. Alpha et al., Milestone progress of the booster commissioning, Nuclear Science and "
     "Techniques (2024) 35:16", "Nuclear Science and Techniques", "35", "", "16", "2024"),
    # the year before the journal (IOP)
    ("M. Alpha, et al, \"Beam position monitoring system at CESR\". 2017 JINST 12 T09005.",
     "JINST", "12", "", "T09005", "2017"),
    # "Volume 54, Issue 5, …, Pages 1535-1540"
    ("S. Alpha, R. Beta and T. Gamma, Overview of the tantalum cladded tungsten solid target, "
     "Nuclear Engineering and Technology, Volume 54, Issue 5, May 2022, Pages 1535-1540",
     "Nuclear Engineering and Technology", "54", "5", "1535-1540", "2022"),
    # a bare page between "vol." and the year
    ("J. Alpha, R. Beta, S. Gamma, V. Delta, J. Comp. Phys. vol. 163, 434, (2000).",
     "J. Comp. Phys.", "163", "", "434", "2000"),
    # a journal, its pages and its year, the volume left out
    ("N. Alpha et al., “Code developments driven by the intensity frontier needs”, Prog. Nucl. "
     "Sci. Technol., pp. 496–501, 2014.", "Prog. Nucl. Sci. Technol.", "", "", "496-501", "2014"),
])
def test_journal_numbers_written_another_way(text, journal, volume, issue, pages, year):
    out = _read(text)
    r = out.ref
    assert out.category == "journal", out.category
    assert r.journal_written == journal
    assert (r.volume, r.issue, r.pages, r.year) == (volume, issue, pages, year)


def test_a_year_or_a_place_is_no_bare_volume():
    # "…, Wiley, New York, 1982" and "IEEE Trans. Nucl. Sci. 2015" give no volume
    assert _read("B. Alpha, Glow Discharge Processes, John Wiley and Sons, New York, 1982."
                 ).category == "book"
    out = _read("A. Alpha, “A title of some length here”, IEEE Trans. Nucl. Sci. 2015.")
    assert out.ref.volume == ""


def test_latex_marks_around_the_volume_and_the_title():
    from src.references import latex_to_plain

    plain = latex_to_plain(r"T. Alpha, \say{Effects of nonmagnetic impurities}, Phys. Rev. Applied, "
                           r"$\boldsymbol{17}$, 014018, 2022.")
    assert plain == ("T. Alpha, “Effects of nonmagnetic impurities”, Phys. Rev. Applied, 17, "
                     "014018, 2022.")
    plain = latex_to_plain(r"N. Alpha et al., A positron source, \href{https://doi.org/10.1103/"
                           r"PhysRevAccelBeams.27.013401}{Phys. Rev. Accel. Beams 27, 013401 (2024)}.")
    assert plain.endswith("Phys. Rev. Accel. Beams 27, 013401 (2024) "
                          "doi:10.1103/PhysRevAccelBeams.27.013401.")
    # a link whose text is the DOI itself is left as it was
    assert latex_to_plain(r"\href{https://doi.org/10.1103/x.1}{10.1103/x.1}") == "10.1103/x.1"


def test_a_symbol_after_a_colon_keeps_its_case():
    from src.annexb.engine import _sentence_case

    assert _sentence_case("Direct Higgs Production: e+e− → H")[0].endswith(": e+e− → H")
    assert _sentence_case("Beam Dynamics: x-ray Sources")[0] == "Beam dynamics: X-ray sources"


# ---------------------------------------------------------------------------
# The model's reading is kept only when it loses nothing the rules had
# ---------------------------------------------------------------------------

def _model(monkeypatch, answer):
    from src.llm import client
    monkeypatch.setattr(client, "is_enabled", lambda: True)
    monkeypatch.setattr(client, "chat", lambda *a, **k: json.dumps(answer))


#: read by the rules as a journal article with no title (so the model is asked)
NO_TITLE = "A. Alpha et al., Phys. Rev. Accel. Beams 20, 054402 (2017)."


def test_a_model_reading_that_drops_the_pages_is_not_used(monkeypatch):
    _model(monkeypatch, {"kind": "journal", "authors": "A. Alpha et al.",
                         "journal": "Phys. Rev. Accel. Beams", "volume": "20", "year": "2017"})
    out = format_reference(NO_TITLE, lookups=False, llm=True)
    assert out.parsed_by == "rules" and out.ref.pages == "054402"


def test_a_model_reading_that_makes_a_published_paper_unpublished_is_not_used(monkeypatch):
    _model(monkeypatch, {"kind": "unpublished", "authors": "A. Alpha et al.", "year": "2017"})
    out = format_reference(NO_TITLE, lookups=False, llm=True)
    assert out.parsed_by == "rules" and out.category == "journal"


def test_a_model_reading_that_keeps_everything_is_used(monkeypatch):
    _model(monkeypatch, {"kind": "journal", "authors": "A. Alpha et al.",
                         "journal": "Phys. Rev. Accel. Beams", "volume": "20",
                         "pages": "054402", "year": "2017"})
    out = format_reference(NO_TITLE, lookups=False, llm=True)
    assert out.parsed_by == "model"


def test_what_a_model_reading_loses_is_named():
    rules = _read("A. Alpha, “A title of a paper”, in Proc. IPAC’23, Venice, Italy, May 2023, "
                  "pp. 10-13. doi:10.18429/JACoW-IPAC2023-MOPA001")
    model = _read("A. Alpha, “A title of a paper”, presented at IPAC’23, Venice, Italy, May 2023.")
    from src.annexb.engine import finish
    from src.annexb.parse import parse
    a = finish(parse(rules.original), rules)
    b = finish(parse(model.original), model)
    assert {"doi", "pages", "published"} <= set(model_loses(a, b))
    assert model_loses(a, a) == []


def test_a_web_address_with_no_scheme_is_read():
    out = _read("Fermilab Accelerator Science and Technology facility, fast.fnal.gov")
    assert out.category == "online" and out.ref.url == "https://fast.fnal.gov"
    assert _read("F. Alpha, Computer code PyNAFF, github.com/nkarast/PyNAFF").ref.url == \
        "https://github.com/nkarast/PyNAFF"
    # two labels and no path, an e-mail address, a journal's name: no address
    for text in ("the pages of cern.ch", "A. Alpha, name@lab.gov", "J.Phys.com 5, 12"):
        assert not _read(text).ref.url
    # a site named before its address: the address written is the reference's
    assert _read("example.ac.kr, https://example.ac.kr/en/intro.do").ref.url == \
        "https://example.ac.kr/en/intro.do"


def test_a_model_reading_keeps_the_authors_and_knows_these_proceedings(monkeypatch):
    # a manual with its authors named is a report with authors: none is left out
    _model(monkeypatch, {"kind": "manual", "authors": "S. Alpha and M. Beta",
                         "title": "General Particle Tracer: the user's reference",
                         "year": "2024"})
    out = format_reference("S. Alpha and M. Beta, “General Particle Tracer: the user's "
                           "reference”, 2024.", lookups=False, llm=True)
    assert out.parsed_by == "model" and out.category == "report"
    assert (out.text or "").startswith("S. Alpha and M. Beta, “General ")
    # "These proceedings" is not the name of a proceedings
    _model(monkeypatch, {"kind": "conference_current", "authors": "G. Alpha et al.",
                         "proceedings": "These proceedings"})
    out = format_reference("G. Alpha et al., These proceedings.", lookups=False, llm=True)
    assert "These proceedings" not in (out.text or "")


def test_what_the_looser_layouts_must_not_read():
    # "Published 25, April 2022" is a date, not volume 25 of "…, Published"
    out = _read("O. Alpha and A. Beta, “Electron ion colliders”, Frontiers in Physics, "
                "Published 25, April 2022. doi:10.3389/fphy.2022.886473")
    assert out.ref.volume == "" and out.ref.journal_written == "Frontiers in Physics"
    # a DOI link around a title alone is not moved into the title
    from src.references import latex_to_plain
    assert latex_to_plain(r"\href{https://doi.org/10.1201/9781315275048}{Plasma physics via "
                          r"computer simulation}") == "Plasma physics via computer simulation"
    # "no.02" is issue 2
    assert _read("K. Alpha et al., “Muon collider forum report”, JINST 19, no.02, T02015 "
                 "(2024).").ref.issue == "2"
