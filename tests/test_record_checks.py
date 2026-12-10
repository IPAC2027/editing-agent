"""The record of the cited paper against what the author wrote.

* the author's own DOI is checked by evidence, not by a loose likeness of titles;
* a JACoW DOI built from a paper ID is added only when DataCite's record of it is
  this paper;
* a DOI found to be another paper's is taken out, with an error, even when a
  possible replacement is offered;
* where the record (surely this paper's) writes the title or an author otherwise,
  the editor gets a suggestion, never a change.

The registries are faked.
"""
from __future__ import annotations

import pytest

from src.annexb import complete, conferences, journals
from src.annexb.engine import build
from src.annexb.model import Name, Outcome, Ref
from src.annexb.record_diff import Record, compare
from src.refcheck import doi as D
from src.refcheck import people
from tests.test_refcheck_doi import article, registry

NIMA = "Nuclear Instruments and Methods in Physics Research Section A"
#: two papers of the same authors in the same journal, sharing words of their titles
ARC = article("10.1016/S0168-9002(97)00822-X", "On the coherent radiation of an electron bunch "
              "moving in an arc of a circle", "Saldin", 1997, NIMA, 398, "373-394")
UNDULATOR = article("10.1016/S0168-9002(98)00623-8", "Radiative interaction of electrons in a "
                    "bunch moving in an undulator", "Saldin", 1998, NIMA, 417, "158-168")


# --- names: one person, however written --------------------------------------

@pytest.mark.parametrize("a, b", [("Döbert", "Doebert"), ("Tomás García", "Tomás"),
                                  ("van der Meer", "Meer"), ("Schömers", "Schoemers"),
                                  ("KRKOTIC", "Krkotić")])
def test_one_family_name_written_two_ways(a, b):
    assert people.same(a, b) and people.same(b, a)


def test_a_name_slipped_or_in_the_wrong_order():
    persons = [("Gulliford", "Colwyn"), ("Bazarov", "Ivan")]
    assert people.place("Colwyn", persons) == ("order", 0)      # the given name as family
    assert people.place("Bazarov", persons) == ("same", 1)
    assert people.place("Papsh", [("Papash", "A.")]) == ("slip", 0)
    assert people.place("Smith", persons) == ("", -1)
    assert not people.readable("BrÃ¼ndermann") and not people.readable("Παράσχου")


# --- the author's own DOI: the record decides by evidence ----------------------

def _fields(title, surname="Saldin", year=1998, volume="", page=""):
    return D.Fields(title=title, surname=surname, year=year, volume=volume, page=page,
                    kind="journal")


def test_a_title_sharing_words_with_the_record_is_only_a_doubt():
    w = D._work_from_crossref(UNDULATOR)
    verdict, why = D.fits_given(_fields(ARC["title"][0]), w)
    assert verdict == "doubt" and "Radiative interaction" in why
    # the volume and first page agreeing as well as the author: the title is the slip
    assert D.fits_given(_fields(ARC["title"][0], volume="417", page="158"), w)[0] == "yes"
    # a title cut short is still the title
    assert D.fits_given(_fields("Radiative interaction of electrons in a bunch"), w)[0] == "yes"


def test_another_first_author_rules_out_a_record_only_nearly_titled_alike():
    w = D._work_from_crossref(article(
        "10.1016/0047-259X(87)90179-5", "Strong consistency of least squares estimates in linear "
        "regression models driven by semimartingales", "Le Breton", 1987,
        "Journal of Multivariate Analysis", 23, "77-92"))
    f = _fields("Strong consistency of least-squares estimates in regression models",
                surname="Robbins", year=1987, volume="23", page="77")
    verdict, why = D.fits_given(f, w)
    assert verdict == "no" and "Le Breton" in why
    # the record's own title, long: the author list is the slip (a suggestion, later)
    f = _fields(w.title, surname="Robbins", year=1987)
    assert D.fits_given(f, w)[0] == "yes"
    # a short title by other people is another paper
    short = D._work_from_crossref(article("10.1/x", "Beam dynamics", "Forest", 1998, "", "", ""))
    assert D.fits_given(_fields("Beam dynamics", surname="Wiedemann"), short)[0] == "no"


def test_a_group_or_a_record_without_people_is_not_compared():
    w = D._work_from_crossref({"DOI": "10.23731/CYRM-2020-0010", "title": ["HL-LHC TDR"],
                               "author": [{"name": "CERN Yellow Reports: Monographs"}]})
    assert w.persons == []
    assert D.first_author_agrees(_fields("x", surname="Aberle"), w) is None
    assert D.first_author_agrees(_fields("x", surname="ATLAS Collaboration"),
                                 D._work_from_crossref(UNDULATOR)) is None


def test_two_dois_swapped_are_each_corrected(monkeypatch):
    registry(monkeypatch, works={ARC["DOI"]: ARC, UNDULATOR["DOI"]: UNDULATOR},
             search=[ARC, UNDULATOR])
    text = ("E. L. Saldin et al., “On the coherent radiation of an electron bunch moving in an "
            "arc of a circle”, Nucl. Instrum. Methods Phys. Res. A, 1998. "
            "doi:10.1016/S0168-9002(98)00623-8")
    report = D.check(text, "journal")
    assert report.status == "corrected" and report.doi.lower() == ARC["DOI"].lower()


def test_a_doubtful_doi_with_nothing_better_stands(monkeypatch):
    registry(monkeypatch, works={UNDULATOR["DOI"]: UNDULATOR}, search=[])
    text = ("E. L. Saldin et al., “On the coherent radiation of an electron bunch moving in an "
            "arc of a circle”, Nucl. Instrum. Methods Phys. Res. A, 1998. "
            "doi:10.1016/S0168-9002(98)00623-8")
    assert D.check(text, "journal").status == "ok"


# --- what the engine does with the verdicts ------------------------------------

def test_an_authors_doi_that_is_another_papers_goes_even_with_a_possible_one(monkeypatch):
    r = Ref(category="journal", title="Overview of CSR codes", journal="Nucl. Instrum. Methods "
            "Phys. Res. A", volume="557", pages="15", year="2006",
            authors=[Name(given="G.", family="Bassi")], et_al=True)
    r.put("doi", "10.1016/j.nima.2006.10.067", "text")
    monkeypatch.setattr(D, "check", lambda text, kind="": D.DoiReport(
        "possible", "10.1016/j.nima.2006.10.067", "10.1016/j.nima.2005.10.067", "Crossref",
        "the cited DOI is another paper's (the record's volume is 571); possibly …"))
    out = Outcome("", r)
    complete._check_doi(r, out)
    assert r.doi == "" and [p.code for p in out.problems] == ["REF-DOI-WRONG"]
    assert out.problems[0].severity == "error"
    assert out.problems[0].message.startswith("Wrong DOI (10.1016/j.nima.2006.10.067):")
    # the paper's DOI found afterwards answers the error
    change = complete._in_place_of_wrong(out, "10.18429/JACoW-X", "refs.jacow.org")
    assert change == ("DOI corrected: the cited DOI 10.1016/j.nima.2006.10.067 is another "
                      "paper's; 10.18429/JACoW-X from refs.jacow.org")
    assert out.problems == []


def test_a_jacow_doi_built_from_a_paper_id_needs_its_record_to_be_this_paper(monkeypatch):
    other = D.Work("10.18429/JACoW-SRF2023-MOPMB009", title="Plasma electrolytic polishing "
                   "technology progress development for Nb and Cu substrates preparation",
                   year=2023, persons=[("Chyhyrynets", "E."), ("Azzolini", "O.")],
                   surnames=["Chyhyrynets", "Azzolini"], source="DataCite")
    this = D.Work("10.18429/JACoW-SRF2023-MOPMB009", title="In situ plasma processing on a "
                  "172 MHz HWR cavity at the Argonne tandem linac accelerator system",
                  year=2023, persons=[("McIntyre", "M. E.")], surnames=["McIntyre"],
                  source="DataCite")
    monkeypatch.setattr(conferences, "find_paper", lambda *a, **k: None)
    monkeypatch.setattr(conferences, "venue", lambda label: {})

    def run(work):
        monkeypatch.setattr(D, "lookup", lambda doi: work)
        r = Ref(category="conference", title="In situ plasma processing on a 172 MHz HWR cavity "
                "at the Argonne tandem linac accelerator system", conference="SRF’23",
                year="2023", authors=[Name(given="M. E.", family="McIntyre")], et_al=True)
        r.put("paper_id", "MOPMB009", "text")
        out = Outcome("", r)
        complete._conference(r, out)
        return r, out

    r, out = run(other)
    assert r.doi == ""
    assert [p.code for p in out.problems] == ["REF-PAPER-ID"]
    assert "Chyhyrynets et al." in out.problems[0].message
    r, out = run(this)
    assert r.doi == "10.18429/JACoW-SRF2023-MOPMB009"
    assert "checked with DataCite" in out.changes[-1]


def test_the_year_goes_with_the_volume_and_pages_the_record_corrects():
    message = {"title": [ARC["title"][0]], "volume": "398", "page": "373-394",
               "issued": {"date-parts": [[1997, 9]]},
               "published-print": {"date-parts": [[1997, 9]]}, "container-title": [NIMA]}
    r = Ref(category="journal", title=ARC["title"][0], journal="Nucl. Instrum. Methods Phys. "
            "Res. A", volume="417", pages="158-168", year="1998")
    r.source["journal"] = "Annex C"
    out = Outcome("", r)
    complete._journal_record(r, out, message, sure=True)
    assert (r.volume, r.pages, r.year) == ("398", "373-394", "1997")
    # an article online in 2017, in the Jan. 2018 issue: the year written stands
    message = {"title": ["Stable architectures for deep neural networks"], "volume": "34",
               "page": "014004", "issued": {"date-parts": [[2017, 12]]},
               "published-print": {"date-parts": [[2018, 1]]}}
    r = Ref(category="journal", title="Stable architectures for deep neural networks",
            journal="Inverse Probl.", volume="34", pages="014004", year="2018")
    complete._journal_record(r, Outcome("", r), message, sure=True)
    assert r.year == "2018"


# --- suggestions where the record writes it otherwise ---------------------------

def _ref(title, *families, et_al=False):
    return Ref(category="journal", title=title, et_al=et_al,
               authors=[Name(given="A.", family=f) for f in families])


def test_a_title_cut_short_or_another_is_a_suggestion():
    r = _ref("Modified lattice of a compact storage ring", "Papash")
    out = Outcome("", r)
    compare(r, out, Record("Modified Lattice of the Compact Storage Ring in the cSTART Project",
                           [("Papash", "A.")], "DataCite"))
    assert [p.code for p in out.problems] == ["REF-TITLE-RECORD"]
    assert out.problems[0].severity == "info"
    assert "“Modified Lattice of the Compact Storage Ring in the cSTART Project”" in \
        out.problems[0].message


@pytest.mark.parametrize("record_title", [
    "FCC Physics Opportunities",                           # the record without the subtitle
    "Optimization of the FCC-ee lattice",                  # spelling only
    "Optimisation of the FCC-ee Lattice",
    "CERN Yellow Reports: Monographs, Vol. 10 (2020): Optimisation of the FCC-ee lattice"])
def test_no_suggestion_for_the_same_title(record_title):
    r = _ref("Optimisation of the FCC-ee lattice" if "Opportunities" not in record_title else
             "FCC physics opportunities: Future Circular Collider conceptual design report",
             "Abada")
    out = Outcome("", r)
    compare(r, out, Record(record_title, [("Abada", "A.")], "Crossref"))
    assert out.problems == []


def test_authors_misspelt_in_the_wrong_order_or_not_listed_are_suggestions():
    r = _ref("Echo-enabled harmonic generation free electron laser", "Xiao", "Stupakov")
    out = Outcome("", r)
    compare(r, out, Record("", [("Xiang", "Dao"), ("Stupakov", "Gennady")], "Crossref"))
    assert out.problems[0].message == ("The Crossref record of this paper does not list A. Xiao "
                                       "(it has Dao Xiang there): check the authors.")
    r = _ref("", "Colwyn", "Bazarov", "Papsh")
    out = Outcome("", r)
    compare(r, out, Record("", [("Gulliford", "Colwyn"), ("Bazarov", "Ivan"),
                                ("Papash", "Alexander")], "Crossref"))
    assert "writes Colwyn Gulliford, not A. Colwyn" in out.problems[0].message
    assert "spells Papash, not Papsh" in out.problems[0].message


def test_authors_left_out_with_no_et_al_are_a_suggestion():
    r = _ref("", "Alpha", "Beta")
    out = Outcome("", r)
    compare(r, out, Record("", [("Alpha", "A."), ("Beta", "B."), ("Gamma", "C.")], "Crossref"))
    assert "lists 3 authors" in out.problems[0].message


@pytest.mark.parametrize("persons", [
    [("BrÃ¼ndermann", "E."), ("Alpha", "A.")],            # garbled: nothing said of the rest
    [(f"Name{i}", "X.") for i in range(40)],                # a collaboration's record
    []])
def test_no_author_suggestion_from_a_record_that_cannot_tell(persons):
    r = _ref("", "Bründermann")
    out = Outcome("", r)
    compare(r, out, Record("", persons, "Crossref"))
    assert out.problems == []


def test_a_chapter_is_not_compared_with_its_books_record(monkeypatch):
    work = D.Work("10.1007/978-94-011-4673-9", title="Hamiltonian Systems with Three or More "
                  "Degrees of Freedom", persons=[("Simó", "C.")], source="Crossref")
    monkeypatch.setattr(D, "lookup", lambda doi: work)
    r = Ref(category="conference", title="Introduction to frequency map analysis",
            proceedings="Proc. Hamiltonian Systems with Three or More Degrees of Freedom")
    r.put("doi", "10.1007/978-94-011-4673-9", "text")
    assert complete._record_of(r, None, None) is None


# --- the journal, the pages, the LaTeX -------------------------------------------

@pytest.mark.parametrize("written, printed", [
    ("Phys Rev Plasma", "Phys. Rev. Plasma"),              # "Plasma" is no shortened word
    ("Nat Rev Phys", "Nat. Rev. Phys."),
    ("Progress In Electromagnetics Research", ""),         # a full title: not this rule's
    ("Computing and Software for Big Science", "")])
def test_an_abbreviation_written_without_periods_gets_them(written, printed):
    assert journals._with_periods(written) == printed
    if printed:
        assert journals.abbreviate(written, online=False)[0] == printed


def test_a_capital_letter_alone_goes_by_the_counts():
    # "J" is the lists' "J." (Journal); a series letter stays bare
    assert journals._with_periods("Eur Phys J") == "Eur. Phys. J."
    assert journals._with_periods("J Phys A") == "J. Phys. A"
    assert journals._with_periods("EPJ Web Conf") == "EPJ Web Conf."     # an acronym stays


def test_a_series_letter_at_the_end_takes_no_period():
    assert journals._no_series_period("Proc. R. Soc. London A.") == "Proc. R. Soc. London A"
    assert journals._no_series_period("Eur. Phys. J.") == "Eur. Phys. J."
    assert journals._no_series_period("J. Vac. Sci. Technol., A") == "J. Vac. Sci. Technol. A"


def test_the_lists_dotted_form_adds_only_periods(monkeypatch):
    monkeypatch.setattr(journals, "_jabref_table", lambda: {})
    monkeypatch.setitem(journals._jabref_by_key, "j vac sci technol a",
                        "J. Vac. Sci. Technol., A")
    monkeypatch.setitem(journals._jabref_by_key, "comput phys commun", "Comput. Phys. Commun.")
    assert journals._dotted("J. Vac. Sci. Technol. A", "j vac sci technol a", True) == ""
    assert journals._dotted("Comput Phys Commun", "comput phys commun", True) == \
        "Comput. Phys. Commun."


def test_the_journal_written_short_is_not_corrected_to_the_records_long_name(monkeypatch):
    full = "Journal of Vacuum Science & Technology A: Vacuum, Surfaces, and Films"
    monkeypatch.setattr(journals, "abbreviate", lambda *a, **k: (
        "J. Vac. Sci. Technol. A: Vac. Surf. Films", "abbrevIso", ""))
    r = Ref(category="journal", title="Ionization of sputtered material in a planar "
            "magnetron discharge", journal="J. Vac. Sci. Technol., A", volume="18",
            pages="2897", year="2000")
    r.source["journal"] = "JabRef"
    r.journal_written = "J. Vac. Sci. Technol. A"
    out = Outcome("", r)
    complete._journal_record(r, out, {"title": [r.title], "container-title": [full],
                                      "volume": "18", "page": "2897"}, sure=True)
    assert r.journal == "J. Vac. Sci. Technol., A"
    assert not any(c.startswith("journal corrected") for c in out.changes)


def test_a_page_range_written_short_is_written_in_full():
    _, out = build("Z. Zhong et al., “Producing parallel x rays with a bent-crystal "
                   "monochromator”, Med. Phys., vol. 28, no. 9, pp. 1931-6, 2001.", online=False)
    assert out.ref.pages == "1931-1936"
    assert "pages written in full: 1931-6 → 1931-1936" in out.changes


def test_a_backslash_at_a_line_end_is_a_space():
    from src.references import latex_to_plain
    assert latex_to_plain("rings”,\\\n  \\textit{Phys. Rev. Accel. Beams}") == \
        "rings”, Phys. Rev. Accel. Beams"



# --- what the IPAC'24 rerun showed ------------------------------------------------

def test_jacows_datacite_names_are_people():
    w = D._work_from_datacite({"attributes": {"doi": "10.18429/JACoW-IPAC2023-MOPA039",
                                              "titles": [{"title": "Effect of electron orbit"}],
                                              "creators": [{"name": "Xu,Derong"},
                                                           {"name": "CERN, Geneva"},
                                                           {"name": "ATLAS Collaboration"}]}})
    assert w.persons[0] == ("Xu", "Derong")
    assert ("ATLAS Collaboration", "") not in w.persons


def test_a_jacow_records_year_is_when_the_proceedings_came_out():
    w = D.Work("10.18429/JACoW-HB2021-MOP06", title="Resonance compensation for high intensity "
               "and high brightness beams in the CERN PSB", year=2024,
               persons=[("Asvesta", "F.")], surnames=["Asvesta"])
    f = _fields(w.title, surname="Asvesta", year=2021)
    assert D.fits_given(f, w)[0] == "yes" and D.match(f, w)[0]
    other = D.Work("10.1/x", title=w.title, year=2024, persons=[("Asvesta", "F.")])
    assert D.fits_given(f, other)[0] == "no"


@pytest.mark.parametrize("title, author, original", [
    # an author list read as the title: the record's first author is named in the reference
    ("A. Blednykh et.al", "", "“A. Blednykh et.al”, in Proc. IPAC’21, paper THPAB238"),
    # no title: the reference's first author is one of the record's people
    ("", "Xu", "D. Xu, M. Blaskiewicz, in Proc. IPAC’23, paper MOPA039")])
def test_a_paper_id_with_no_real_title_needs_the_records_author(title, author, original):
    work = D.Work("10.18429/JACoW-X", title="An overview of the collective effects",
                  persons=[("Blednykh", "A."), ("Xu", "D.")], surnames=["Blednykh", "Xu"])
    authors = [Name(given="D.", family=author)] if author else []
    r = Ref(category="conference", title=title, authors=authors)
    assert complete._another_paper_by_id(r, work, original) == ""
    r = Ref(category="conference", title=title, authors=[Name(given="K.", family="Smith")])
    assert complete._another_paper_by_id(r, work, "K. Smith, in Proc. IPAC’21") != ""


def test_a_mistyped_et_al_and_a_bracket_after_a_doi():
    from src.annexb.names import parse_authors
    names, et_al, ok = parse_authors("S. Jeon t al")
    assert [n.plain() for n in names] == ["S. Jeon"] and et_al and ok
    assert parse_authors("M. Schmidt, T. Alt")[1] is False
    assert D.clean("10.1016/j.ieri.2012.09.013]") == "10.1016/j.ieri.2012.09.013"
    assert D.first_author_agrees(_fields("x", surname="al"), D._work_from_crossref(ARC)) is None
    xu = D.Work("10.1/x", persons=[("Xu", "Derong")])
    assert D.first_author_agrees(_fields("x", surname="Xu"), xu) is True       # two letters


def test_the_published_paper_over_its_preprint():
    f = _fields("A conditional latent autoregressive recurrent model", surname="Rautela",
                year=2024)
    f.kind = ""
    article = D.Work("10.1038/s41598-024-68944-0", title=f.title, year=2024,
                     type="journal-article", surnames=["Rautela"])
    preprint = D.Work("10.21203/rs.3.rs-4183897/v1", title=f.title, year=2024,
                      type="posted-content", surnames=["Rautela"])
    assert D._pick(f, {"a": article, "b": preprint}) is article


def test_a_journal_naming_an_institution_is_still_a_journal():
    from src.annexb import bib
    assert not bib._names_no_journal("Proceedings of the Institution of Electrical Engineers")
    assert not bib._names_no_journal("IEEE Transactions on Nuclear Science")
    assert bib._names_no_journal("CERN, Geneva")
    assert bib._names_no_journal("SLAC National Accelerator Laboratory")


# ---------------------------------------------------------------------------
# What the record fills: the issue and month, a title never written, a page range,
# and a paper "presented at" a conference that is in its proceedings
# ---------------------------------------------------------------------------

def _crossref(monkeypatch, *items, datacite=None, refdb=None, by_author=None):
    """Crossref answers a DOI with its record and any search with *items*; DataCite
    a DOI with its record and a search with *by_author*."""
    from src.refcheck import doi as registry

    works = {i["DOI"].lower(): i for i in items}
    datacite = {k.lower(): v for k, v in (datacite or {}).items()}

    def get(url, params=None, service="crossref"):
        if url == "https://refs.jacow.org/internal/text":
            return 200, {"query": refdb or []}
        if url.startswith("https://api.crossref.org/works/"):
            item = works.get(url.split("/works/", 1)[1].lower())
            return (200, {"message": item}) if item else (404, None)
        if url == "https://api.crossref.org/works":
            return 200, {"message": {"items": list(items)}}
        if url.startswith("https://api.datacite.org/dois/"):
            item = datacite.get(url.split("/dois/", 1)[1].lower())
            return (200, {"data": item}) if item else (404, None)
        if url.startswith("https://api.datacite.org/dois"):
            return 200, {"data": by_author or []}
        return 404, None

    monkeypatch.setattr(registry, "_get", get)


_PRAB = {"DOI": "10.1103/physrevaccelbeams.20.054402", "type": "journal-article",
         "title": ["Start-to-end simulation of the microbunching instability experiment"],
         "author": [{"family": "Qiang", "given": "J."}, {"family": "Ding", "given": "Y."}],
         "issued": {"date-parts": [[2017, 5, 30]]},
         "container-title": ["Physical Review Accelerators and Beams"],
         "volume": "20", "issue": "5", "page": "054402", "article-number": "054402"}


def test_a_journal_article_with_no_title_is_found_by_its_journal_volume_and_page(monkeypatch):
    from src.annexb.engine import format_reference

    other = dict(_PRAB, DOI="10.1103/physrevaccelbeams.20.014203", page="014203",
                 title=["Another paper of the same author"])
    other["article-number"] = "014203"
    _crossref(monkeypatch, other, _PRAB)
    out = format_reference("J. Qiang and Y. Ding, Phys. Rev. Accel. Beams 20, 054402 (2017).",
                           llm=False)
    assert out.text == ("J. Qiang and Y. Ding, “Start-to-end simulation of the microbunching "
                        "instability experiment”, Phys. Rev. Accel. Beams, vol. 20, no. 5, "
                        "p. 054402, May 2017. doi:10.1103/physrevaccelbeams.20.054402")
    # with no year written, the journal must be the record's too
    _crossref(monkeypatch, dict(_PRAB, **{"container-title": ["Physical Review Letters"]}))
    out = format_reference("J. Qiang and Y. Ding, Phys. Rev. Accel. Beams 20, 054402.",
                           llm=False)
    assert not out.ref.doi and not out.ref.title


def test_the_issue_and_month_are_the_records_unless_switched_off(monkeypatch):
    from src.annexb.engine import format_reference

    _crossref(monkeypatch, _PRAB)
    text = ("J. Qiang and Y. Ding, “Start-to-end simulation of the microbunching instability "
            "experiment”, Phys. Rev. Accel. Beams, vol. 20, p. 054402, 2017. "
            "doi:10.1103/physrevaccelbeams.20.054402")
    assert "vol. 20, no. 5, p. 054402, May 2017." in (format_reference(text, llm=False).text or "")
    # a month of another year than the one printed is not this volume's
    late = dict(_PRAB, issued={"date-parts": [[2016, 12, 30]]})
    _crossref(monkeypatch, late)
    assert "p. 054402, 2017." in (format_reference(text, llm=False).text or "")
    _crossref(monkeypatch, _PRAB)
    monkeypatch.setenv("REFERENCE_ISSUE_MONTH", "false")
    assert "vol. 20, p. 054402, 2017." in (format_reference(text, llm=False).text or "")


def test_an_article_number_is_not_replaced_by_the_articles_own_page_count(monkeypatch):
    from src.annexb.engine import format_reference

    tasc = {"DOI": "10.1109/tasc.2018.2810215", "type": "journal-article",
            "title": ["Impact of the number of dpa on the superconducting properties"],
            "author": [{"family": "Alpha", "given": "R."}],
            "issued": {"date-parts": [[2018, 6]]}, "volume": "28", "issue": "4", "page": "1-5",
            "container-title": ["IEEE Transactions on Applied Superconductivity"]}
    text = ("R. Alpha, “Impact of the number of dpa on the superconducting properties”, IEEE "
            "Trans. Appl. Supercond., vol. 28, {}2018. doi:10.1109/TASC.2018.2810215")
    _crossref(monkeypatch, tasc)
    out = format_reference(text.format("p. 4007905, "), llm=False)
    assert "vol. 28, no. 4, p. 4007905, Jun. 2018." in (out.text or "")
    assert not any("pages corrected" in c for c in out.changes)
    # none written: the record's pages are all there is (the first article of a volume
    # does begin on page 1)
    out = format_reference(text.format(""), llm=False)
    assert "pp. 1-5" in (out.text or "")
    # the record's own article number is the page
    _crossref(monkeypatch, dict(tasc, **{"article-number": "4007905"}))
    out = format_reference(text.format(""), llm=False)
    assert "vol. 28, no. 4, p. 4007905, Jun. 2018." in (out.text or "")


def test_a_first_page_is_completed_to_the_records_range(monkeypatch):
    from src.annexb.engine import format_reference

    jmo = {"DOI": "10.1080/09500349908231378", "type": "journal-article",
           "title": ["Free-space propagation of ultrashort pulses"],
           "author": [{"family": "Caron", "given": "C. F. R."}],
           "issued": {"date-parts": [[1999, 11]]}, "volume": "46", "issue": "13",
           "page": "1881-1891", "container-title": ["Journal of Modern Optics"]}
    _crossref(monkeypatch, jmo)
    out = format_reference("C. F. R. Caron, “Free-space propagation of ultrashort pulses”, J. Mod. "
                           "Opt., vol. 46, p. 1881, 1999. doi:10.1080/09500349908231378", llm=False)
    assert "vol. 46, no. 13, pp. 1881-1891, Nov. 1999." in (out.text or "")
    assert any(c.startswith("pages completed from Crossref") for c in out.changes)


_TUPM = {"id": 1, "doi": "10.18429/JACoW-IPAC2023-TUPM007",
         "name": "S. Alpha and Y. Beta, “High gradient accelerating structures for a booster "
                 "linac”, in <em>Proc. 14th Int. Particle Accelerator Conf. (IPAC'23)</em>, "
                 "Venice, Italy, May 2023, pp. 2205-2208."}
_TUPM_DATACITE = {"attributes": {
    "doi": "10.18429/jacow-ipac2023-tupm007",
    "titles": [{"title": "High gradient accelerating structures for a booster linac"}],
    "creators": [{"familyName": "Alpha", "givenName": "S."}, {"familyName": "Beta",
                                                              "givenName": "Y."}],
    "publicationYear": 2023, "types": {"resourceTypeGeneral": "ConferencePaper"}}}


def test_a_paper_presented_at_a_conference_and_in_its_proceedings_is_published(monkeypatch):
    from src.annexb.engine import format_reference

    _crossref(monkeypatch, refdb=[_TUPM],
              datacite={"10.18429/JACoW-IPAC2023-TUPM007": _TUPM_DATACITE})
    text = ("S. Alpha and Y. Beta, “High gradient accelerating structures for a booster linac”, "
            "presented at IPAC’23, Venice, Italy, May 2023, paper TUPM007{}.")
    want = ("S. Alpha and Y. Beta, “High gradient accelerating structures for a booster linac”, "
            "in Proc. IPAC’23, Venice, Italy, May 2023, pp. 2205-2208. "
            "doi:10.18429/JACoW-IPAC2023-TUPM007")
    for said in ("", ", unpublished"):
        out = format_reference(text.format(said), llm=False)
        assert out.text == want, out.text
        assert any(c.startswith("written as a published paper") for c in out.changes)
    # not in refs.jacow.org's proceedings: it stays as the author wrote it
    _crossref(monkeypatch)
    out = format_reference(text.format(""), llm=False)
    assert "presented at IPAC’23" in (out.text or "") and "unpublished" in (out.text or "")


def test_a_jacow_paper_with_no_title_is_named_by_its_paper_id(monkeypatch):
    from src.annexb.engine import format_reference

    _crossref(monkeypatch, refdb=[_TUPM],
              datacite={"10.18429/JACoW-IPAC2023-TUPM007": _TUPM_DATACITE})
    # (the paper ID with no "paper" before it, and two letters after its number)
    for text in ("S. Alpha and Y. Beta, Proc. IPAC’23, Venice, Italy, TUPM007.",
                 "S. Alpha et al., IPAC'2023, TUPM007"):
        out = format_reference(text, llm=False)
        assert "“High gradient accelerating structures for a booster linac”, in Proc. IPAC’23, " \
               "Venice, Italy, May 2023, pp. 2205-2208. doi:10.18429/JACoW-IPAC2023-TUPM007" \
               in (out.text or ""), out.text
    from src.annexb.engine import build
    assert build("Q. Alpha et al., Proc. eeFACT2016, Daresbury, UK, TUT1AH2.")[1].ref.paper_id \
        == "TUT1AH2"


def test_a_jacow_paper_with_no_title_or_id_is_named_by_its_authors_or_page(monkeypatch):
    from src.annexb.engine import format_reference

    _crossref(monkeypatch, refdb=[_TUPM], by_author=[_TUPM_DATACITE],
              datacite={"10.18429/JACoW-IPAC2023-TUPM007": _TUPM_DATACITE})
    want = ("“High gradient accelerating structures for a booster linac”, in Proc. IPAC’23, "
            "Venice, Italy, May 2023, pp. 2205-2208. doi:10.18429/JACoW-IPAC2023-TUPM007")
    # every author the record's
    out = format_reference("S. Alpha and Y. Beta, in Proceedings of IPAC’23 (2023).", llm=False)
    assert want in (out.text or ""), out.text
    # the first page the paper's
    out = format_reference("S. Alpha et al., in Proc. IPAC’23, Venice, Italy, May 2023, "
                           "pp. 2205-2208.", llm=False)
    assert want in (out.text or ""), out.text
    # "et al." and no page: the one paper of that author there is only offered
    out = format_reference("S. Alpha et al., in Proc. IPAC’23, Venice, Italy, May 2023.",
                           llm=False)
    assert not out.ref.doi and not out.ref.title
    assert any(p.code == "REF-DOI-POSSIBLE" for p in out.problems)
