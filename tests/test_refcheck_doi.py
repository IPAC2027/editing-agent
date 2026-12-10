"""src.refcheck.doi: finding a missing DOI, correcting a wrong one, never guessing.

The registries are faked (Crossref, DataCite, doi.org): each case is one NAPAC'25's
editors met, author's reference against their final version.
"""
from __future__ import annotations

import pytest

from src.refcheck import doi as D
from src.refcheck import fix

REAL_GET = D._get        # captured before the fixtures replace it


def registry(monkeypatch, *, works=None, search=None, datacite=None, jacow_search=None,
             handles=None):
    works = {k.lower(): v for k, v in (works or {}).items()}
    datacite = {k.lower(): v for k, v in (datacite or {}).items()}
    asked = []

    def get(url, params=None, service="crossref"):
        asked.append(url)
        if url == "https://api.crossref.org/works":
            return 200, {"message": {"items": search or []}}
        if url.startswith("https://api.crossref.org/works/"):
            item = works.get(url.split("/works/", 1)[1].lower())
            return (200, {"message": item}) if item else (404, None)
        if url == "https://api.datacite.org/dois":
            return 200, {"data": jacow_search or []}
        if url.startswith("https://api.datacite.org/dois/"):
            item = datacite.get(url.split("/dois/", 1)[1].lower())
            return (200, {"data": item}) if item else (404, None)
        if url.startswith("https://doi.org/api/handles/"):
            known = (handles or {}).get(url.rsplit("/handles/", 1)[1].lower())
            return (200, {"responseCode": 1}) if known else (404, None)
        raise AssertionError(url)

    monkeypatch.setattr(D, "_get", get)
    return asked


def article(doi, title, family, year, journal, volume, page, kind="journal-article"):
    return {"DOI": doi, "title": [title], "author": [{"family": family}],
            "issued": {"date-parts": [[year]]}, "container-title": [journal],
            "volume": str(volume), "page": str(page), "type": kind}


def jacow(doi, title, family, year, container):
    return {"id": doi.lower(), "attributes": {"doi": doi, "titles": [{"title": title}],
            "creators": [{"familyName": family}], "publicationYear": year,
            "container": {"title": container}, "types": {"resourceTypeGeneral": "ConferencePaper"}}}


TAC = article("10.1109/TAC.2012.2225514", "Minimum-seeking for CLFs: Universal semiglobally "
              "stabilizing feedback under unknown control directions", "Scheinker", 2013,
              "IEEE Transactions on Automatic Control", 58, "1107-1122")
CDC = article("10.1109/CDC.2012.6426821", "Minimum-seeking for CLFs: Universal semiglobally "
              "stabilizing feedback under unknown control directions", "Scheinker", 2012,
              "2012 IEEE 51st Conference on Decision and Control (CDC)", "", "1234-1239",
              kind="proceedings-article")


def test_a_missing_doi_is_found_and_the_journal_article_is_not_the_conference_paper(monkeypatch):
    registry(monkeypatch, search=[CDC, TAC])
    raw = ("A. Scheinker and M. Krstić, “Minimum-seeking for CLFs: Universal semiglobally "
           "stabilizing feedback under unknown control directions”, IEEE Trans. Autom. Control, "
           "vol. 58, no. 5, pp. 1107-1122, 2013.")
    report = D.check(raw)
    assert (report.status, report.doi) == ("found", "10.1109/TAC.2012.2225514")
    result = fix(raw, facts={"doi": (report.doi, report.source)})
    assert result.text.endswith("pp. 1107-1122, 2013. doi:10.1109/TAC.2012.2225514")


def test_a_doi_that_does_not_exist_is_corrected_from_the_title(monkeypatch):
    right = article("10.1103/PhysRevSTAB.2.114202", "Space charge dynamics in high intensity "
                    "rings", "Holmes", 1999, "Physical Review Special Topics - Accelerators and "
                    "Beams", 2, "114202")
    registry(monkeypatch, search=[right])
    raw = ("J. A. Holmes et al., “Space charge dynamics in high intensity rings”, Phys. Rev. "
           "Spec. Top. Accel. Beams, vol. 2, p. 114202, Nov. 1999. doi:10.1103/PhysRevSTAB.2114202")
    report = D.check(raw)
    assert report.status == "corrected" and report.doi == "10.1103/PhysRevSTAB.2.114202"
    assert "does not exist, a typo" in report.reason
    text = fix(raw, facts={"doi_fix": (report.written, report.doi, report.source,
                                       report.reason)}).text
    assert text.endswith("Nov. 1999. doi:10.1103/PhysRevSTAB.2.114202")


def test_another_papers_doi_is_corrected(monkeypatch):
    other = article("10.1103/PhysRevAccelBeams.27.094601", "Something else entirely about "
                    "lattices", "Nobody", 2024, "Physical Review Accelerators and Beams", 27,
                    "094601")
    right = jacow("10.18429/JACoW-IPAC2024-WEPR52", "Bmad-Julia: a Julia environment for "
                  "accelerator simulations including machine learning", "Sagan", 2024,
                  "Proc. IPAC'24")
    registry(monkeypatch, works={other["DOI"]: other}, jacow_search=[right])
    raw = ("D. Sagan et al., “Bmad-Julia: a Julia environment for accelerator simulations "
           "including machine learning”, in Proc. IPAC’24, Nashville, TN, USA, May 2024, pp. "
           "2612-2615. doi:10.1103/PhysRevAccelBeams.27.094601")
    report = D.check(raw)
    assert report.status == "corrected" and report.doi == "10.18429/JACoW-IPAC2024-WEPR52"
    assert "another paper's" in report.reason


def test_a_jacow_doi_cut_short_or_with_a_typo_is_completed(monkeypatch):
    right = jacow("10.18429/JACoW-ERL2019-THCOYBS02", "Commissioning of the energy recovery "
                  "linac at Cornell", "Hoffstaetter", 2019, "Proc. ERL'19")
    registry(monkeypatch, jacow_search=[right])
    raw = ("G. Hoffstaetter et al., “Commissioning of the energy recovery linac at Cornell”, in "
           "Proc. ERL’19, Berlin, Germany, Sep. 2019, pp. 1-4. doi:10.18429/JACoW-ERL2019-THCOBS02")
    report = D.check(raw)
    assert report.status == "corrected" and report.doi == "10.18429/JACoW-ERL2019-THCOYBS02"


def test_a_jacow_paper_id_makes_its_doi(monkeypatch):
    paper = jacow("10.18429/JACoW-NAPAC2019-TUPLM24", "Electron heating by ions in cooling "
                  "rings", "Zhao", 2019, "Proc. NAPAC'19")
    registry(monkeypatch, datacite={paper["attributes"]["doi"]: paper})
    raw = ("H. Zhao and M. Blaskiewicz, “Electron heating by ions in cooling rings”, in Proc. "
           "NAPAC’19, Lansing, MI, USA, Sep. 2019, paper TUPLM24.")
    report = D.check(raw)
    assert (report.status, report.doi) == ("found", "10.18429/JACoW-NAPAC2019-TUPLM24")


def test_two_records_that_fit_equally_are_offered_for_the_editor_to_choose(monkeypatch):
    third = article("10.1142/8335", "Accelerator physics", "Lee", 2018, "", "", "", kind="book")
    fourth = article("10.1142/11111", "Accelerator physics", "Lee", 2018, "", "", "", kind="book")
    registry(monkeypatch, search=[third, fourth])
    raw = "S.-Y. Lee, Accelerator Physics. Singapore: World Scientific, 2018."
    report = D.check(raw, "book")
    # Not "found": two editions fit; one is offered, the other named.
    assert report.status == "possible" and len(report.others) == 1
    assert "Other close records" in report.reason


def test_a_right_doi_is_left_alone_and_no_answer_changes_nothing(monkeypatch):
    right = article("10.1103/PhysRevLett.104.174801", "Test of crab-waist collisions at the "
                    "DAΦNE Φ factory", "Zobov", 2010, "Physical Review Letters", 104, "174801")
    registry(monkeypatch, works={right["DOI"]: right})
    raw = ("M. Zobov et al., “Test of crab-waist collisions at DAΦNE Φ-factory”, Phys. Rev. "
           "Lett., vol. 104, p. 174801, 2010. doi:10.1103/PhysRevLett.104.174801")
    assert D.check(raw).status == "ok"
    monkeypatch.setattr(D, "_get", lambda *a, **k: D.UNREACHABLE)
    assert D.check(raw).status == "unknown"


def test_a_talk_or_an_arxiv_paper_is_not_searched(monkeypatch):
    asked = registry(monkeypatch, search=[TAC])
    assert D.check("S. Nagaitsev, “The EIC accelerator”, presented at NAPAC’25, Sacramento, CA, "
                   "USA, Aug. 2025, paper MOXP01, this conference.").status == "none"
    assert D.check("A. B, “Title of preprint”, Jan. 2025, arXiv:2501.10602.").status == "none"
    assert asked == []


def test_a_doi_that_does_not_exist_and_no_replacement_is_for_the_editor(monkeypatch):
    registry(monkeypatch)
    raw = ("A. Alpha, “A title nobody indexed”, J. Unknown Res., vol. 1, p. 2, 2020. "
           "doi:10.9999/does.not.exist")
    report = D.check(raw)
    assert report.status == "unresolved"
    issues = {i.code: i for i in __import__("src.refcheck", fromlist=["lint"]).lint(
        raw, facts={"doi_problem": (report.written, report.reason)})}
    assert issues["REF-DOI-UNRESOLVED"].who == "editor"


def test_a_dois_spelling_is_repaired_without_asking():
    assert fix("A. B, “T”, Phys. Rev. Lett., vol. 1, p. 2, 2020. doi:10,1103/PhysRevLett.1.2").text \
        .endswith("doi:10.1103/PhysRevLett.1.2")
    assert fix("A. B, “T”, Phys. Rev. Lett., vol. 1, p. 2, 2020. "
               "doi:10.1103/physrevstab.17.021007\\vskip3mm").text.endswith(
        "doi:10.1103/physrevstab.17.021007")


def test_screening_offers_the_corrected_doi_with_its_reason(monkeypatch):
    from src import references

    right = article("10.1080/00295450.2021.1997057", "Neutron yields from accelerator targets",
                    "Smith", 2021, "Nuclear Technology", 208, "1-12")
    registry(monkeypatch, search=[right])
    monkeypatch.setenv("AIAGENT_OFFLINE", "0")
    monkeypatch.setenv("LLM_ENABLED", "false")

    class Formatter:
        def process_record(self, raw):
            return {"rec": {}, "flags": [], "derived_fields": [], "provenance": {},
                    "integrity": {"verdict": "verified"}, "source": "heuristic", "formatted": raw}
    monkeypatch.setattr(references, "_agent", lambda offline, llm: Formatter())
    raw = ("J. Smith, “Neutron yields from accelerator targets”, Nucl. Technol., vol. 208, pp. "
           "1-12, 2021. doi:10.1080/00295450.2021")
    result = references.screen_reference(raw, offline=False)
    assert result.after.endswith("doi:10.1080/00295450.2021.1997057")
    assert "does not exist" in result.message or "Wrong DOI" in result.message or \
        "wrong DOI corrected" in result.message



def test_page_numbers_are_not_years_and_a_year_is_not_a_volume():
    f = D.fields_of("C. Liu et al., “Reconfiguration of RHIC straight sections”, in Proc. IPAC’22, "
                    "Bangkok, Thailand, Jun. 2022, pp. 1916–1919. doi:10.18429/JACoW-IPAC2022-WEPOPT034")
    assert f.year == 2022
    f = D.fields_of("J. Duris et al., “Bayesian optimization of a free-electron laser”, Phys. Rev. "
                    "Lett., Dec 2020, p. 124801.")
    assert f.volume == "" and f.year == 2020


def test_a_record_title_with_markup_still_matches():
    f = D.fields_of("Z. Omarov et al., “Comprehensive symmetric-hybrid ring design for a proton EDM "
                    "experiment at below 10^-29 e cm”, Phys. Rev. D, vol. 105, p. 032001, 2022.")
    w = D.Work("10.1103/PhysRevD.105.032001", title="Comprehensive symmetric-hybrid ring design "
               "for a proton EDM experiment at below <mml:math><mml:msup>10</mml:msup></mml:math> "
               "e cm", surnames=["Omarov"], year=2022, volume="105", page="032001",
               type="journal-article", container="Physical Review D")
    assert D.match(f, w, strict=False)[0] and D.match(f, w)[0]


def test_without_a_title_the_record_must_show_volume_and_page(monkeypatch):
    report = D.Work("10.2172/809659", title="Something at Fermilab", surnames=["Mokhov"], year=2003,
                    type="report")
    f = D.fields_of("N. V. Mokhov, Nucl. Instrum. Methods Phys. Res., Sect. A, vol. 506, no. 1-2, "
                    "pp. 99-115, 2003.")
    assert not D.match(f, report)[0]


def test_a_bare_title_gives_only_a_possible_doi(monkeypatch):
    found = article("10.2172/2203271", "Localized beam-induced heating analysis of the EIC vacuum "
                    "chamber components", "Sangroula", 2023, "", "", "", kind="report")
    registry(monkeypatch, search=[found])
    report = D.check("M. Sangroula et al., “Localized Beam-induced Heating Analysis of the EIC "
                     "Vacuum Chamber Components”.")
    # Too little to be sure, so not "found": offered for the editor to check.
    assert report.status == "possible" and report.doi == "10.2172/2203271"


def test_a_looser_match_says_what_differs(monkeypatch):
    near = article("10.1103/PhysRevAccelBeams.24.044001", "Beam intensity effects in the Fermilab "
                   "Booster synchrotron", "Eldred", 2021, "Physical Review Accelerators and Beams",
                   24, "044001")
    registry(monkeypatch, search=[near])
    raw = ("J. Eldred et al., “Beam intensity effects in Fermilab Booster synchrotron”, Phys. Rev. "
           "Accel. Beams, 2020.")
    report = D.check(raw)
    assert report.status in ("found", "possible")
    if report.status == "possible":
        assert "check" not in report.reason and "2021, not 2020" in report.reason
    text = fix(raw, facts={"doi_possible": ("", report.doi, report.source, report.reason)}).text \
        if report.status == "possible" else ""
    if text:
        assert text.endswith("doi:10.1103/PhysRevAccelBeams.24.044001")


def test_a_possible_doi_is_never_automatic():
    raw = "A. B, “Some title of a paper”, Phys. Rev. Lett., vol. 1, p. 2, 2020."
    result = fix(raw, facts={"doi_possible": ("", "10.1103/PhysRevLett.1.2", "Crossref",
                                              "possibly 10.1103/PhysRevLett.1.2")})
    assert result.text.endswith("doi:10.1103/PhysRevLett.1.2")
    assert not result.presentation_only
    assert result.applied[-1].message.startswith("Possible DOI, check it before accepting")


def test_an_arxiv_web_address_is_an_arxiv_paper(monkeypatch):
    asked = registry(monkeypatch, search=[TAC])
    assert D.check("A. Shemyakin, “Orbit response measurements with oscillating trajectories”, "
                   "FERMILAB-TM-2763-AD, Sep. 2021. https://arxiv.org/abs/2109.11589").status == "none"
    assert asked == []



def test_the_publisher_and_the_kind_of_work_must_agree():
    f = D.fields_of("K. Khare et al., “Fourier optics and computational imaging”, Springer, 2015.")
    wiley = D.Work("10.1002/9781118900352", title="Fourier Optics and Computational Imaging",
                   surnames=["Khare"], year=2015, type="book", publisher="Wiley")
    assert f.kind == "book" and not D.match(f, wiley)[0]
    f = D.fields_of("A. Zelenski et al., “Optically pumped polarized H- ion source for RHIC spin "
                    "physics”, Rev. Sci. Instr., 73, 2002, 888")
    proceedings = D.Work("10.1142/9789812777683_0031", title="Optically pumped polarized H- ion "
                         "source for RHIC spin physics", surnames=["Zelenski"], year=2002,
                         type="proceedings-article", container="Spin 2000 proceedings")
    assert not D.match(f, proceedings)[0]
    f = D.fields_of("J. T. M. Lyles et al., “New concept for a high power 805 MHz RF amplifier”, in "
                    "Proc. LINAC’24, Chicago, IL, USA, Aug. 2024, pp. 1-4.")
    report = D.Work("10.2172/2447583", title="New concept for a high power 805 MHz RF amplifier",
                    surnames=["Lyles"], year=2024, type="report")
    assert not D.match(f, report)[0]



def test_a_chapters_doi_is_right_when_the_chapter_is_named(monkeypatch):
    chapter = article("10.1007/978-3-031-59979-8_11", "FFAG, Linear", "Méot", 2024, "Understanding "
                      "the Physics of Particle Accelerators", "", "", kind="book-chapter")
    registry(monkeypatch, works={chapter["DOI"]: chapter})
    raw = ("F. Méot, “Understanding the Physics of Particle Accelerators”, Chapter 11- FFAG, Linear, "
           "Springer, 2024. doi:10.1007/978-3-031-59979-8_11")
    assert D.check(raw).status == "ok"



def test_a_correction_keeps_the_authors_capitals_and_jacows_form():
    assert D.display("10.1103/physrevstab.2.114202", "10.1103/PhysRevSTAB.2114202") == \
        "10.1103/PhysRevSTAB.2.114202"
    assert D.display("10.18429/jacow-ipac2025-tupm114", "10.18429/JACoW-IPAC25-TUPM114") == \
        "10.18429/JACoW-IPAC2025-TUPM114"
    raw = ("R. Kazimi, “An extraction scheme”, in Proc. IPAC’25, Taipei, Taiwan, Jun. 2025, pp. "
           "1407-1410. doi:10.18429/JACoW-IPAC25-TUPM114")
    text = fix(raw, facts={"doi_fix": ("10.18429/JACoW-IPAC25-TUPM114",
                                       "10.18429/JACoW-IPAC2025-TUPM114", "DataCite",
                                       "the cited DOI does not exist")}).text
    assert text.endswith("doi:10.18429/JACoW-IPAC2025-TUPM114")



def test_a_conference_label_is_not_a_paper_id(monkeypatch):
    paper = jacow("10.18429/JACoW-HB2023-TUA2I1", "Xsuite: an integrated beam physics simulation "
                  "framework", "Iadarola", 2024, "Proc. HB'23")
    registry(monkeypatch, datacite={paper["attributes"]["doi"]: paper})
    report = D.check("G. Iadarola et al., “Xsuite: An Integrated Beam Physics Simulation "
                     "Framework,” JACoW HB2023, TUA2I1 (2024).")
    assert (report.status, report.doi) == ("found", "10.18429/JACoW-HB2023-TUA2I1")


def test_a_looser_match_with_two_disagreements_is_not_offered():
    f = D.fields_of("J. D. Jackson, “Classical electrodynamics”, Wiley, 1999.")
    review = D.Work("10.1119/1.19136", title="Classical Electrodynamics, 3rd ed.",
                    surnames=["Jackson"], year=1999, type="journal-article",
                    container="American Journal of Physics", publisher="AAPT")
    assert not D.loose_match(f, review)[0]


STAB = article("10.1103/physrevstab.2.114202", "Space charge dynamics in high intensity rings",
               "Holmes", 1999, "Physical Review Special Topics - Accelerators and Beams", 2,
               "114202")


def test_volume_and_page_are_read_without_a_title():
    f = D.fields_of("J. A. Holmes et al., Phys. Rev. ST Accel. Beams 2, 114202 (1999).")
    assert (f.volume, f.page, f.year) == ("2", "114202", 1999)
    f = D.fields_of("A. Alpha, Nucl. Instrum. Methods Phys. Res. A 500 (2003) 123.")
    assert (f.volume, f.page) == ("500", "123")
    f = D.fields_of("H. Sugimoto et al., JINST 19 (2024) 02, P02012, Feb. 6, 2024.")
    assert (f.volume, f.page) == ("19", "P02012")


def test_the_near_spellings_start_with_what_the_reference_suggests():
    f = D.fields_of("J. A. Holmes et al., Phys. Rev. ST Accel. Beams 2, 114202 (1999).")
    spellings = D.near_spellings("10.1103/PhysRevSTAB.2114202", f)
    assert spellings[0] == "10.1103/PhysRevSTAB.2.114202"
    assert len(spellings) <= 24
    assert "10.1103/PhysRevAccelBeams.27.064403" in D.near_spellings(
        "10.1130/PhysRevAccelBeams.27.064403", D.Fields())


def test_a_dot_left_out_is_corrected_when_the_search_finds_nothing(monkeypatch):
    # Crossref's search gives nothing; the near spelling exists and its record agrees.
    asked = registry(monkeypatch, works={"10.1103/PhysRevSTAB.2.114202": STAB},
                     handles={"10.1103/physrevstab.2.114202": True})
    raw = ("J. A. Holmes et al., Phys. Rev. ST Accel. Beams 2, 114202 (1999). "
           "doi:10.1103/PhysRevSTAB.2114202")
    report = D.check(raw)
    assert (report.status, report.doi) == ("corrected", "10.1103/PhysRevSTAB.2.114202")
    assert "a dot left out" in report.reason
    assert sum("/handles/" in u for u in asked) <= 24
    result = fix(raw, facts={"doi_fix": (report.written, report.doi, report.source,
                                          report.reason)})
    assert result.text.endswith("doi:10.1103/PhysRevSTAB.2.114202")


def test_a_wrong_digit_or_prefix_is_corrected_from_the_references_own_numbers(monkeypatch):
    right = article("10.1103/PhysRevAccelBeams.27.064403", "Interplay of space charge, "
                    "intrabeam scattering, and synchrotron radiation", "Zampetakis", 2024,
                    "Physical Review Accelerators and Beams", 27, "064403")
    registry(monkeypatch, works={"10.1103/PhysRevAccelBeams.27.064403": right},
             handles={"10.1103/physrevaccelbeams.27.064403": True})
    base = "M. Zampetakis et al., Phys. Rev. Accel. Beams 27, 064403, Mar. 2024. doi:"
    for written, slip in (("10.1103/PhysRevAccelBeams.27.064413", "'1' for '0'"),
                          ("10.1103/PhysRevAccelBeams.27.06443", "a character left out"),
                          ("10.1103/PhysRevAccelBeams.27.064430", "two characters swapped"),
                          ("10.1130/PhysRevAccelBeams.27.064403", "the prefix is 10.1103"),
                          ("10.1103/PhysRevAccelBeams.27.O64403", "'O' for '0'")):
        report = D.check(base + written)
        assert (report.status, report.doi) == ("corrected", "10.1103/PhysRevAccelBeams.27.064403")
        assert slip in report.reason


def test_a_near_spelling_with_nothing_to_check_it_against_is_only_possible(monkeypatch):
    registry(monkeypatch, works={"10.1103/PhysRevSTAB.2.114202": STAB},
             handles={"10.1103/physrevstab.2.114202": True})
    report = D.check("doi:10.1103/PhysRevSTAB.2114202")
    assert (report.status, report.doi) == ("possible", "10.1103/PhysRevSTAB.2.114202")


def test_a_near_spelling_whose_record_disagrees_is_not_taken(monkeypatch):
    registry(monkeypatch, works={"10.1103/PhysRevSTAB.2.114202": STAB},
             handles={"10.1103/physrevstab.2.114202": True})
    report = D.check("J. A. Holmes et al., Phys. Rev. ST Accel. Beams 2, 114202 (2009). "
                     "doi:10.1103/PhysRevSTAB.2114202")
    assert report.status == "unresolved"


def test_two_near_spellings_that_fit_equally_are_not_chosen_between(monkeypatch):
    twin = dict(STAB, DOI="10.1103/physrevstab.21.14202")
    registry(monkeypatch, works={"10.1103/PhysRevSTAB.2.114202": STAB,
                                 "10.1103/PhysRevSTAB.21.14202": twin},
             handles={"10.1103/physrevstab.2.114202": True,
                      "10.1103/physrevstab.21.14202": True})
    report = D.check("J. A. Holmes, “Space charge dynamics in high intensity rings”. "
                     "doi:10.1103/PhysRevSTAB.2114202")
    assert report.status != "corrected"


def test_another_papers_doi_one_digit_away_is_corrected(monkeypatch):
    other = article("10.1103/PhysRevAccelBeams.27.064404", "Something else entirely about "
                    "magnets", "Other", 2024, "Physical Review Accelerators and Beams", 27,
                    "064404")
    right = article("10.1103/PhysRevAccelBeams.27.064403", "Interplay of space charge",
                    "Zampetakis", 2024, "Physical Review Accelerators and Beams", 27, "064403")
    registry(monkeypatch, works={"10.1103/PhysRevAccelBeams.27.064404": other,
                                 "10.1103/PhysRevAccelBeams.27.064403": right},
             handles={"10.1103/physrevaccelbeams.27.064403": True})
    report = D.check("M. Zampetakis et al., Phys. Rev. Accel. Beams 27, 064403, Mar. 2024. "
                     "doi:10.1103/PhysRevAccelBeams.27.064404")
    assert (report.status, report.doi) == ("corrected", "10.1103/PhysRevAccelBeams.27.064403")
    assert "another paper's" in report.reason


def test_too_many_requests_is_waited_out_not_taken_for_no_answer(monkeypatch):
    import httpx

    codes = [429, 429, 200]

    class Answer:
        def __init__(self, code):
            self.status_code, self.headers = code, {"Retry-After": "1"}

        def json(self):
            return {"message": {"DOI": "10.1103/PhysRevSTAB.2.114202"}}

    monkeypatch.setattr(httpx, "get", lambda *a, **k: Answer(codes.pop(0)))
    slept = []
    monkeypatch.setattr(D.time, "sleep", slept.append)
    status, body = REAL_GET("https://api.crossref.org/works/10.1103/PhysRevSTAB.2.114202")
    assert status == 200 and body["message"]["DOI"]
    assert slept.count(1.0) == 2


def test_without_a_title_a_possible_doi_must_have_the_volume_and_page():
    f = D.fields_of("J. M. Byrd, et al. Phys. Rev. Lett. 89, 224801 (2002).")
    erratum = D.Work("10.1103/physrevlett.89.139901", title="Erratum: something else",
                     surnames=["Byrd"], year=2002, volume="89", page="139901",
                     type="journal-article", container="Physical Review Letters")
    assert not D.loose_match(f, erratum)[0]
    right = D.Work("10.1103/physrevlett.89.224801", title="Coherent synchrotron radiation",
                   surnames=["Byrd"], year=2002, volume="89", page="224801",
                   type="journal-article", container="Physical Review Letters")
    assert D.loose_match(f, right)[0]


# ---------------------------------------------------------------------------
# Finding the DOIs IPAC'24's editors found
# ---------------------------------------------------------------------------

def test_an_article_number_is_the_same_paper_whatever_pages_the_record_gives():
    f = D.fields_of("P. Ferracin et al., “The HL-LHC low-beta quadrupole magnet MQXF: From short "
                    "models to long prototypes”, IEEE Trans. Appl. Supercond., vol. 29, no. 5, "
                    "p. 4001309, 2019.", "journal")
    ieee = D.Work("10.1109/tasc.2019.2895908", title="The HL-LHC Low-β Quadrupole Magnet MQXF: "
                  "From Short Models to Long Prototypes", surnames=["Ferracin"], year=2019,
                  volume="29", page="1-9", type="journal-article",
                  container="IEEE Transactions on Applied Superconductivity")
    assert D.match(f, ieee) == (True, "")                  # "1-9": the article's own pages
    numbered = D.Work("10.1/x", title=ieee.title, surnames=["Ferracin"], year=2019, volume="29",
                      page="11-19", article="4001309", type="journal-article")
    assert D.match(f, numbered) == (True, "")
    other = D.Work("10.1/y", title=ieee.title, surnames=["Ferracin"], year=2019, volume="29",
                   page="11-19", type="journal-article")
    assert not D.match(f, other)[0]


def test_a_first_author_one_slip_off_is_still_the_paper_with_the_records_title():
    f = D.fields_of("S. Nagatisev et al., “Experimental demonstration of relativistic electron "
                    "cooling”, Phys. Rev. Lett., vol. 96, p. 044801, Jan. 2006.", "journal")
    w = D.Work("10.1103/physrevlett.96.044801", title="Experimental Demonstration of "
               "Relativistic Electron Cooling", surnames=["Nagaitsev", "Broemmelsiek"], year=2006,
               volume="96", page="044801", type="journal-article")
    assert D.match(f, w) == (True, "")
    stranger = D.Work("10.1/z", title=w.title, surnames=["Kim"], year=2006, volume="96",
                      page="044801", type="journal-article")
    assert not D.match(f, stranger)[0]


def test_a_paper_the_bibliographic_query_buries_is_found_by_its_title(monkeypatch):
    right = article("10.1038/nphoton.2007.76", "Operation of a free-electron laser from the extreme "
                    "ultraviolet to the water window", "Ackermann", 2007, "Nature Photonics", 1,
                    "336-342")
    junk = article("10.4161/bact.1.4.17280", "The first phage electron micrographs", "Ackermann",
                   2011, "Bacteriophage", 1, "225-227")
    asked = []

    def get(url, params=None, service="crossref"):
        asked.append(dict(params or {}))
        if url == "https://api.crossref.org/works":
            return 200, {"message": {"items": [right] if "query.title" in params else [junk]}}
        if url == "https://api.datacite.org/dois":
            return 200, {"data": []}
        raise AssertionError(url)

    monkeypatch.setattr(D, "_get", get)
    report = D.check("W. Ackermann et al., “Operation of a free-electron laser from the extreme "
                     "ultraviolet to the water window”, Nat. Photonics, vol. 1, p. 336, 2007.",
                     "journal")
    assert (report.status, report.doi) == ("found", "10.1038/nphoton.2007.76")
    title_query = next(p for p in asked if "query.title" in p)
    assert title_query["filter"] == "from-pub-date:2005,until-pub-date:2008"


def test_the_article_is_taken_over_its_report_its_reprint_or_its_withdrawal(monkeypatch):
    title = "Commissioning of the advanced rare isotope separator ARIS at FRIB"
    paper = article("10.1016/j.nimb.2023.04.025", title, "Portillo", 2023,
                    "Nuclear Instruments and Methods in Physics Research Section B", 540, "151-157")
    withdrawn = article("10.1016/j.nimb.2023.04.022", "WITHDRAWN: " + title, "Portillo", 2023,
                        "Nuclear Instruments and Methods in Physics Research Section B", 540,
                        "168-173")
    report = article("10.2172/1", title, "Portillo", 2023, "", "", "", kind="report")
    registry(monkeypatch, search=[report, withdrawn, paper])
    found = D.check(f"M. Portillo et al., “{title}”, Nucl. Instrum. Methods Phys. Res. B, vol. 540, "
                    "Jul. 2023.", "journal")
    assert (found.status, found.doi) == ("found", "10.1016/j.nimb.2023.04.025")


def test_a_jacow_conference_paper_gets_jacows_doi_not_a_labs_copy(monkeypatch):
    title = "Cavity production and testing of the first C75 cryomodule for CEBAF"
    osti = article("10.2172/1905295", title, "Ciovati", 2022, "International Conference on RF "
                   "Superconductivity (20th)", "", "", kind="proceedings-article")
    own = jacow("10.18429/JACoW-SRF2021-MOPCAV001", title, "Ciovati", 2021, "")
    own["attributes"]["types"] = {"resourceTypeGeneral": "Text"}
    registry(monkeypatch, search=[osti], jacow_search=[own])
    found = D.check(f"G. Ciovati et al., “{title}”, in Proc. SRF’21, East Lansing, MI, USA, "
                    "Jun.-Jul. 2021, p. 250.", "conference")
    assert (found.status, found.doi) == ("found", "10.18429/JACoW-SRF2021-MOPCAV001")


def test_without_a_title_the_first_authors_one_paper_there_is_only_possible(monkeypatch):
    mine = jacow("10.18429/JACoW-IPAC2016-WEPMY020", "Integration of a terawatt laser at the "
                 "CERN SPS beam for the AWAKE experiment", "Fedosseev", 2016, "")
    theirs = jacow("10.18429/JACoW-IPAC2016-TUOBB03", "CERN AWAKE facility readiness for first "
                   "beam", "Bracco", 2016, "")
    asked = registry(monkeypatch, jacow_search=[theirs, mine])
    report = D.check("V. Fedosseev et al., in Proc. IPAC’16, Busan, Korea, May 2016.", "conference")
    assert (report.status, report.doi) == ("possible", "10.18429/JACoW-IPAC2016-WEPMY020")
    assert "no title" in report.reason and "Integration of a terawatt laser" in report.reason
    assert asked.count("https://api.datacite.org/dois") == 1


def test_datacite_is_asked_for_a_possessive_as_a_prefix():
    assert D._jacow_words("Long-term plans to increase Fermilab's proton intensity") == \
        ["long", "term", "plans", "increase", "fermilab*", "proton", "intensity"]


def test_a_jacow_paper_of_another_conference_or_paper_id_is_another_paper():
    work = D.Work(doi="10.18429/JACoW-IPAC2024-TUPG02", title="ALBA II accelerator upgrade "
                  "project status", surnames=["Pérez"], year=2024)
    f = D.Fields(title="ALBA II accelerator upgrade project status", surname="Pérez",
                 year=2023, conference=("IPAC", "2023"))
    ok, why = D.match(f, work)
    assert not ok and "IPAC2024" in why
    f = D.Fields(title="Double mini-betay lattice of TPS storage ring", surname="Chiu", year=2011,
                 conference=("IPAC", "2011"), paper="WEPC035")
    work = D.Work(doi="10.18429/JACoW-IPAC2011-THPE030", title=f.title, surnames=["Chiu"],
                  year=2011)
    assert D.match(f, work) == (False, "the record is paper THPE030, not WEPC035")


@pytest.mark.parametrize("written, record", [
    ("MOPLO12", "MOPL012"), ("MOPMO34", "MOPM034"), ("TUAO02", "TUA002"),
    ("WET3AH2", "WET3AH25"), ("TUPS05", "TUPS06")])
def test_a_slip_in_the_paper_id_is_the_same_paper(written, record):
    f = D.Fields(title="Status of the beam commissioning", surname="Sun", year=2024,
                 conference=("IPAC", "2024"), paper=written)
    work = D.Work(doi=f"10.18429/JACoW-IPAC2024-{record}", title=f.title, surnames=["Sun"],
                  year=2024)
    assert D.match(f, work)[0]


def test_any_paper_id_the_reference_writes_may_be_the_one():
    f = D.Fields(title="MC4 test results", surname="Wei", year=2024, conference=("IPAC", "2024"),
                 paper="MC4", papers=("MC4", "TUIYGD3"))
    work = D.Work(doi="10.18429/JACoW-IPAC2024-TUIYGD3", title=f.title, surnames=["Wei"], year=2024)
    assert D.match(f, work)[0]


def test_a_conference_never_held_or_the_records_first_page_rejects_no_record(monkeypatch):
    from src.annexb import conferences
    monkeypatch.setattr(conferences, "venue", lambda label: {"city": "Busan"}
                        if label.text in ("IPAC’16", "SRF’21", "SRF’22") else {})
    work = D.Work(doi="10.18429/JACoW-IPAC2016-TUOAA03", title="Long-term plans to increase "
                  "Fermilab's proton intensity", surnames=["Holmes"], year=2016)
    f = D.Fields(title=work.title, surname="Holmes", year=2016, conference=("IPAC", "2007"))
    assert D.match(f, work)[0]                       # IPAC'07 never was
    work = D.Work(doi="10.18429/JACoW-SRF2021-THPFAV006", title="Degradation and recovery of "
                  "the LHC RF cryomodule performance", surnames=["Turaj"], year=2021, page="746")
    f = D.Fields(title=work.title, surname="Turaj", year=2022, conference=("SRF", "2022"),
                 page="746")
    assert D.match(f, work)[0]                       # the same pages: the label is a slip
    f.page = "12"
    assert not D.match(f, work)[0]


def test_a_record_whose_title_lacks_a_name_the_reference_gives_is_another_work():
    f = D.Fields(title="EuPRAXIA@SPARC_LAB conceptual design report", surname="Alesini",
                 year=2020)
    work = D.Work(doi="10.1140/epjst/e2020-000127-8", title="EuPRAXIA Conceptual Design Report",
                  surnames=["Assmann", "Alesini"], year=2020)
    ok, why = D.match(f, work)
    assert not ok and "SPARC" in why


def test_proceedings_published_as_a_series_are_neither_kind_against_the_other():
    f = D.Fields(kind="journal", container="AIP Conf. Proc.", volume="592")
    work = D.Work(doi="10.1063/1.1420419", type="proceedings-article",
                  container="AIP Conference Proceedings")
    assert D._kind_conflict(f, work) == ""
