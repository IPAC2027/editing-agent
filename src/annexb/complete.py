"""Fill what Appendix B's layout needs and the reference does not say, from the registries.

* JACoW papers: refs.jacow.org (authors, pages, place, month, paper ID, DOI); failing
  that, the JACoW conference list (place and month) and the DOI JACoW gives every paper
  since 2015 and IPAC2014 (10.18429/JACoW-<CONF><YEAR>-<PAPER>), checked with DataCite.
* Everything with a DOI: the DOI is checked first (:mod:`src.refcheck.doi`: it exists,
  belongs to this reference, typos corrected, a missing one found); then the DOI's
  Crossref record gives the volume, pages, year, the full author list and the journal's
  short title, and for a conference paper the event's place and month.
* "et al." with six authors or fewer is written out from the record (Table 2).

A value from a registry fills a gap; it replaces the author's own value only when
the record is certainly the same paper (the DOI checked, or the title alike and the
conference or journal the same). Every value added or replaced is named, with its
source, on the editor's card.
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata

from src.annexb import conferences, journals
from src.annexb.model import MONTHS, Name, Outcome, Problem, Ref
from src.annexb.names import from_record, parse_authors, same_people
from src.annexb.parse import Parsed

log = logging.getLogger(__name__)

_DOI_KIND = {"conference": "conference_published", "conference_unpublished":
             "conference_unpublished", "conference_current": "conference_current",
             "journal": "journal", "accepted": "journal_accepted", "submitted": "journal_submitted",
             "arxiv": "arxiv", "online": "web", "book_chapter": "book_chapter", "book": "book",
             "report": "report", "technical_report": "report", "thesis": "thesis",
             "unpublished": "unpublished", "private": "private_comm"}
_PRINTS_DOI = {"conference", "journal", "arxiv", "book_chapter", "book", "report",
               "technical_report", "thesis", "manual"}


def _set(r: Ref, out: Outcome, name: str, value: str, source: str, *, replace: bool = False
         ) -> None:
    """Fill a field (or replace it when *replace*); the editor's card says so."""
    if not value:
        return
    old = getattr(r, name)
    if old == value:
        return
    if old and not replace:
        return
    r.put(name, value, source)


def crossref_message(doi: str) -> dict | None:
    from src.refcheck import doi as registry

    if doi.lower().startswith(("10.18429/", "10.48550/")):
        return None
    answer = registry._get(f"https://api.crossref.org/works/{registry.clean(doi)}")
    if answer is registry.UNREACHABLE:
        return None
    status, body = answer
    if status != 200 or not body:
        return None
    return body.get("message") or None


def _record_authors(message: dict) -> list[Name]:
    out = []
    for a in message.get("author") or []:
        if a.get("family"):
            out.append(from_record(a["family"], a.get("given", "")))
        elif a.get("name"):
            out.append(Name(literal=a["name"]))
    return out


def _expand_et_al(r: Ref, out: Outcome, names: list[Name], source: str, *,
                  record_et_al: bool = False) -> None:
    """Table 2: "et al." only for more than six authors; fewer are listed."""
    if not names or not r.et_al or record_et_al or len(names) <= len(r.authors):
        return
    if len(names) <= 6 and r.authors and names[0].key() == r.authors[0].key():
        r.authors = names
        r.et_al = False
        r.source["authors"] = source
        out.changes.append(f"author list written out from {source} ({len(names)} authors; "
                           "Appendix B uses “et al.” only for more than six)")


# ---------------------------------------------------------------------------
# The DOI
# ---------------------------------------------------------------------------

def _check_doi(r: Ref, out: Outcome) -> None:
    from src.annexb.categories import render
    from src.refcheck import doi as registry

    if r.category not in _PRINTS_DOI or r.category == "arxiv":
        return
    probe = r.copy()
    probe.doi = r.doi
    text = render(probe)
    # (an entry whose type is doubtful is matched against a record of any kind)
    kind = "" if r.source.get("category", "").startswith("doubtful") else _DOI_KIND.get(r.category, "")
    try:
        report = registry.check(text, kind)
    except Exception:  # noqa: BLE001 — no verdict, nothing changes
        log.debug("ignored", exc_info=True)
        return
    if report.status in ("found", "corrected") and report.doi:
        before = r.doi
        r.put("doi", report.doi, report.source or "Crossref")
        out.changes.append((f"DOI corrected: {report.reason}" if before else
                            f"DOI added: {report.reason}"))
    elif report.status == "possible" and report.doi and report.written:
        # The author's DOI is another paper's (or no DOI at all): it goes, whatever the
        # closest record offered in its place
        out.problems.append(Problem("REF-DOI-WRONG", f"Wrong DOI ({r.doi}): {report.reason}. "
                                    "Needs the right DOI, from the paper itself.", "doi", "error"))
        r.doi = ""
        r.source.pop("doi", None)
    elif report.status == "possible" and report.doi:
        out.problems.append(Problem("REF-DOI-POSSIBLE", "Possible DOI, check it before "
                                    f"adding: {report.reason}.", "doi", "info"))
    elif report.status in ("wrong", "unresolved"):
        out.problems.append(Problem("REF-DOI-WRONG", f"Wrong DOI ({r.doi}): {report.reason}. "
                                    "Needs the right DOI, from the paper itself.", "doi", "error"))
        r.doi = ""
        r.source.pop("doi", None)


# ---------------------------------------------------------------------------
# Conference papers
# ---------------------------------------------------------------------------

def kind_by_search(r: Ref, out: Outcome, declared: str) -> None:
    """A reference whose kind is doubtful (an @article with no journal, or "journal =
    {CERN, Geneva}") is looked up by its title in refs.jacow.org: a JACoW paper with that
    title and one of its authors is a conference paper, whatever the entry type says.
    Failing that, the editor is told, with the nearest JACoW paper by the same authors
    when there is one (the author may cite it by another title)."""
    from src.refcheck.doi import title_similarity
    why = r.source.get("category", "").removeprefix("doubtful: ")
    if not r.title:
        return
    mine = {n.key() for n in r.authors if n.key()}
    try:
        paper = conferences.find_paper(r.title)
        nearby = conferences.refdb_search(" ".join(
            [r.authors[0].family] if r.authors and r.authors[0].family else []) + " " + r.title) or []
    except Exception:  # noqa: BLE001 — no answer: the type stands, and the editor is told
        log.debug("ignored", exc_info=True)
        paper, nearby = None, []

    def shared(p) -> bool:
        names, _, _ = parse_authors(", ".join(p.authors))
        theirs = {n.key() for n in names if n.key()}
        return bool(mine & theirs) or not (mine and theirs)

    def year_fits(p) -> bool:
        return not (r.year and p.year) or abs(int(r.year) - int(p.year)) <= 1

    if paper and paper.label and shared(paper) and year_fits(paper):
        r.category = "conference"
        out.category = "conference"
        for name in ("journal", "journal_written", "volume", "issue", "book", "publisher"):
            setattr(r, name, "")
            r.source.pop(name, None)
        r.put("conference", paper.label.text, "refs.jacow.org")
        r.source["category"] = "refs.jacow.org"
        out.changes.append(f"written as a conference paper ({why}): refs.jacow.org has it as "
                           f"{paper.label.text} paper {paper.paper_id or '?'}")
        return
    near = None
    for p in nearby:
        if p.label and shared(p) and mine and year_fits(p) and \
                title_similarity(r.title, p.title) >= 0.45:
            near = p
            break
    hint = (f" Possibly the {near.label.text} paper {near.paper_id} “{near.title}” "
            f"(refs.jacow.org, the same authors)." if near and near.label else "")
    out.problems.append(Problem("BIB-TYPE", f"@{declared}, but {why}: check the entry type."
                                + hint, "category", "warning"))


def _jacow_doi_parts(doi: str) -> tuple[str, str, str] | None:
    m = re.fullmatch(r"10\.18429/JACoW-([A-Za-z]+)[-_]?(\d{4})-([A-Za-z0-9]+)", doi or "", re.I)
    return (m.group(1), m.group(2), m.group(3).upper()) if m else None


def _conference(r: Ref, out: Outcome):
    found = conferences.label_in(r.conference) if r.conference else None
    label = found[0] if found else None
    parts = _jacow_doi_parts(r.doi)
    if parts and not label:
        series = conferences.SERIES.get(parts[0].lower())
        if series:
            label = conferences.Label(series, parts[1])
            _set(r, out, "conference", label.text, "DOI")
            _proceedings_by_label(r, out, label)
    if parts and not r.paper_id:
        r.paper_id = parts[2]
    here = conferences.current()
    if r.category == "conference_current" and here and label is None:
        # "…, this conference": the conference being edited, written by its label
        # (Appendix B's example: "presented at IPAC’25, Taipei, Taiwan, Jun. 2025,
        # paper MOAB01, this conference")
        label = here
        _set(r, out, "conference", label.text, "the conference being edited")
    if label:
        label = _label_as_written(r, out, label)
        from src.annexb.classify import settle_current
        settle_current(r, out)
    if r.category == "conference_current" and label == here and r.title:
        _paper_of_this_conference(r, out)
    paper = None
    if not r.title and label:
        # no title: the paper ID, else the authors or the first page, name the paper
        _doi_by_paper_id(r, out, label)
        _paper_by_author(r, out, label)
    if not r.title and r.doi:
        from src.refcheck import doi as registry
        work = registry.lookup(r.doi)                 # a JACoW DOI's DataCite record
        if isinstance(work, registry.Work) and work.title:
            from src.annexb.engine import _sentence_case
            r.put("title", _sentence_case(work.title)[0], work.source or "DataCite")
            out.changes.append(f"title added from {work.source or 'DataCite'}: “{r.title}”")
    if r.title and (label or parts):
        try:
            paper = conferences.find_paper(r.title, label, r.paper_id, r.doi)
        except Exception:  # noqa: BLE001
            log.debug("ignored", exc_info=True)
            paper = None
    if paper:
        src = "refs.jacow.org"
        if not r.title and paper.title:
            from src.annexb.engine import _sentence_case
            r.put("title", _sentence_case(paper.title)[0], src)
        if paper.label and not label:
            label = paper.label
            _set(r, out, "conference", label.text, src)
        sure = True
        if r.category == "conference_unpublished" and label and label != here and \
                (paper.pages or paper.doi):
            # "presented at IPAC’23, …, unpublished" for a paper that is in the
            # proceedings: Appendix B's published form, with its pages and DOI
            r.category = out.category = "conference"
            r.status = ""
            out.changes.append(
                f"written as a published paper: refs.jacow.org has it in Proc. {label.text}"
                + (f", pp. {paper.pages}" if "-" in paper.pages else
                   f", p. {paper.pages}" if paper.pages else ""))
        published = r.category == "conference"
        for name in ("city", "state", "country", "month", "pages", "paper_id"):
            value = getattr(paper, name)
            if name == "pages" and not published:
                continue                          # "presented at …" has no pages
            if not value:
                continue
            old = getattr(r, name)
            if name == "pages" and old and "-" not in value and re.split(r"\s*[-–]+\s*", old)[0] == value:
                continue                          # "746-750" is no slip for the record's "746"
            if old and old != value and name in ("pages", "month", "city", "country", "state"):
                out.changes.append(f"{name} corrected from {src}: {old} → {value}")
                _set(r, out, name, value, src, replace=True)
            elif not old:
                _set(r, out, name, value, src)
        if paper.year and label and paper.year == label.year:
            _set(r, out, "year", paper.year, src, replace=True)
        if paper.doi and not r.doi and published:
            r.put("doi", paper.doi, src)
            out.changes.append(_in_place_of_wrong(out, paper.doi, src))
        names, _, ok = parse_authors(", ".join(paper.authors))
        if ok and sure:
            _expand_et_al(r, out, names, src, record_et_al=paper.et_al)
    label = _label_by_doi(r, out, label, paper)
    if paper and label:
        _doi_of_another_publication(r, out, label)
    if label:
        place = conferences.venue(label)
        if r.city and place.get("city") and not _same_place(r.city, place["city"]):
            out.problems.append(Problem(
                "REF-PLACE", f"{label.text} was held in {place['city']}, not {r.city}: check "
                "the conference and its place.", "city", "warning"))
            place = {}                      # which of the two is wrong is the editor's call
        for name in ("city", "state", "country", "month"):
            value = place.get(name, "")
            if value and not getattr(r, name):
                _set(r, out, name, value, "JACoW conference list")
        if not r.year or (r.year != label.year and r.source.get("year") == "text"):
            if r.year and r.year != label.year:
                out.changes.append(f"year corrected to the conference's: {r.year} → {label.year}")
            r.put("year", label.year, "conference label")
        _doi_by_paper_id(r, out, label)
    return paper


def _doi_by_paper_id(r: Ref, out: Outcome, label) -> None:
    """Every JACoW paper since 2015 (and IPAC2014) has a DOI, made of its conference and
    its paper ID; DataCite's record of it must be this paper."""
    if r.doi or not r.paper_id or r.category != "conference" or \
            not (int(label.year) >= 2015 or label.doi_id == "IPAC2014"):
        return
    from src.refcheck import doi as registry
    candidate = f"10.18429/JACoW-{label.doi_id}-{r.paper_id.upper()}"
    work = registry.lookup(candidate)
    if not isinstance(work, registry.Work):
        return
    why = _another_paper_by_id(r, work, out.original)
    if why:
        # the paper ID is the author's word; DataCite's record of it says
        # another paper (an ID mistyped, or taken from a wrong link)
        if not any(p.code == "REF-PAPER-ID" for p in out.problems):
            out.problems.append(Problem(
                "REF-PAPER-ID", f"Paper {r.paper_id.upper()} of {label.text} is "
                f"{registry._describe(work)} by {why} in DataCite, not this paper: "
                "check the paper ID (no DOI added).", "paper_id", "warning"))
    else:
        r.put("doi", candidate, "DataCite")
        out.changes.append(_in_place_of_wrong(
            out, candidate, f"JACoW's DOI for paper {r.paper_id}, checked with "
            "DataCite"))


def _paper_by_author(r: Ref, out: Outcome, label) -> None:
    """A JACoW paper cited with no title and no paper ID ("A. Alpha, B. Beta and C. Gamma,
    in Proc. HB’23", "…, in Proc. FEL’19, pp. 711-714"): of the first author's papers at
    that conference (DataCite), the one whose authors are all the reference's, or that
    begins on the page written. One such paper is the paper; anything less stays a
    possible DOI for the editor."""
    from src.refcheck import doi as registry
    from src.refcheck import people

    first = r.authors[0].family if r.authors else ""
    if r.doi or r.title or not first:
        return
    f = registry.Fields(surname=first, container=f"Proc. {label.text}",
                        kind="conference_published")
    try:
        works = [w for w in registry._by_author(f) if w.doi and w.title]
    except Exception:  # noqa: BLE001
        log.debug("ignored", exc_info=True)
        return
    mine = [people.keys(a.family) for a in r.authors if a.family]
    sure: list[tuple] = []
    for w in works:
        theirs = [people.keys(family) for family, _ in w.persons]
        if not r.et_al and len(mine) >= 2 and len(mine) == len(theirs) and \
                all(any(a & b for b in theirs) for a in mine):
            sure.append((w, "by these authors"))
            continue
        page = re.split(r"\s*[-–]+\s*", r.pages)[0] if r.pages else ""
        if page:
            try:
                paper = conferences.find_paper(w.title, label, "", w.doi)
            except Exception:  # noqa: BLE001
                log.debug("ignored", exc_info=True)
                paper = None
            if paper and paper.pages and re.split(r"\s*[-–]+\s*", paper.pages)[0] == page:
                sure.append((w, f"on page {page}"))
    if len(sure) != 1:
        return
    work, how = sure[0]
    shown = registry.display(work.doi)
    r.put("doi", shown, "DataCite")
    out.changes.append(_in_place_of_wrong(
        out, shown, f"the paper {how} in Proc. {label.text}, from DataCite"))


def _in_place_of_wrong(out: Outcome, doi: str, source: str) -> str:
    """The change a DOI found for the paper makes: "DOI added", or, when the author's DOI
    was another paper's (and so taken out, with an error), "DOI corrected" — the error
    is answered."""
    wrong = [p for p in out.problems if p.code == "REF-DOI-WRONG"]
    if not wrong:
        return (f"DOI added from {source}: {doi}" if " " not in source else
                f"DOI added: {doi} ({source})")
    out.problems = [p for p in out.problems if p.code != "REF-DOI-WRONG"]
    cited = re.match(r"Wrong DOI \((10\.[^\s]+)\):", wrong[0].message)
    return (f"DOI corrected: the cited DOI {cited.group(1) + ' ' if cited else ''}"
            f"is another paper's; {doi} from {source}")


def _another_paper_by_id(r: Ref, work, original: str = "") -> str:
    """"" when DataCite's record of the DOI built from the reference's paper ID is the
    paper the reference describes (its title, and its first author); else who wrote the
    record's paper ("S. Chyhyrynets et al."). A DOI built from an ID alone has nothing
    else behind it, so a doubt is a no. A "title" that is no title (an author list read
    as one, "A. Blednykh et.al"; "S-H") counts as none: then the reference's first author
    among the record's people, or the record's first author named in the reference, will
    do."""
    from src.refcheck import doi as registry
    from src.refcheck import people

    title = r.title if len(registry.content_words(r.title)) >= 3 and \
        not re.search(r"\bet\.?\s*al\b", r.title) else ""
    f = registry.Fields(title=title, surname=r.authors[0].family if r.authors else "")
    verdict, _ = registry.fits_given(f, work)
    if verdict == "yes" and title:
        return ""
    names = [p[0] for p in work.persons] or [s for s in work.surnames if s]
    if not title:
        if registry.first_author_agrees(f, work):
            return ""
        words = {k for w in re.findall(r"[^\W\d_][^\W\d_'’\-]+", original or "")
                 for k in people.keys(w)}
        if names and people.keys(names[0]) & words:
            return ""
    return (names[0] + (" et al." if len(names) > 1 else "")) if names else "other authors"


def _doi_of_another_publication(r: Ref, out: Outcome, label) -> None:
    """refs.jacow.org has the paper in *label*'s proceedings, so a DOI the tool found for
    it elsewhere is kept only when its record is in those proceedings too (IEEE's PAC’99
    volume is; "AIP Conference Proceedings" is not LINAC’02: the same title published
    twice is two publications)."""
    if not r.doi or r.source.get("doi") in (None, "text") or _jacow_doi_parts(r.doi):
        return
    message = crossref_message(r.doi)
    container = " ".join(str(x) for x in (message or {}).get("container-title") or [])
    if not container:
        return
    named = conferences.label_from_name(container, label.year)
    if named and named.series == label.series:
        return
    out.changes.append(f"DOI left out: {r.doi} is a paper in {container}, not in Proc. "
                       f"{label.text}")
    r.doi = ""
    r.source.pop("doi", None)


def _label_by_doi(r: Ref, out: Outcome, label, paper):
    """A JACoW DOI names its conference, so the label written beside it is corrected to it
    when the DOI is surely the paper's (found by the tool, or refs.jacow.org gives it for
    the title): "IPAC’07, Busan, Korea, 2016" with 10.18429/JACoW-IPAC2016-TUOAA03 is
    IPAC’16. The place and month written, the other edition's, give way to the DOI's."""
    parts = _jacow_doi_parts(r.doi)
    series = conferences.SERIES.get(parts[0].lower()) if parts else None
    if not parts or not series or not label:
        return label
    own = conferences.Label(series, parts[1])
    confirmed = r.source.get("doi") not in (None, "text") or bool(
        paper and paper.doi and paper.doi.lower() == r.doi.lower())
    if (own.series, own.year) == (label.series, label.year) or not confirmed:
        return label
    out.changes.append(f"conference corrected from the DOI: {label.text} → {own.text}")
    _set(r, out, "conference", own.text, "DOI", replace=True)
    there = conferences.venue(own).get("city", "")
    same_place = bool(r.city and there and _same_place(r.city, there))
    for name in ("city", "state", "country", "month"):
        if name != "month" and same_place:
            continue                      # "Busan, Korea" was right for the DOI's edition too
        if r.source.get(name) in ("text", "JACoW conference list"):
            setattr(r, name, "")
            r.source.pop(name, None)
    return own


def _proceedings_by_label(r: Ref, out: Outcome, label) -> None:
    """A JACoW DOI names the conference, so a name written out ("Proc. International
    Particle Accelerators Conference") is written by its label: "in Proc. IPAC’24"
    (Appendix B). A name that is another series' is left for the editor."""
    written = r.proceedings
    if not written or r.conference != label.text:
        return
    named = conferences.label_from_name(re.sub(r"^Proc\.\s*", "", written), label.year)
    if named and named.series != label.series:
        return
    r.proceedings = ""
    out.changes.append(f"conference written by its label, from the DOI: {written} → "
                       f"Proc. {label.text}")


def _same_place(written: str, listed: str) -> bool:
    a, b = (re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", x).lower()) for x in (written, listed))
    return bool(a) and (a == b or a in b or b in a)


def _label_as_written(r: Ref, out: Outcome, label):
    """The label, unless the year and the city written beside it are another
    edition's: "IPAC’15, Nashville, USA, May 2024" is IPAC’24 (IPAC’15 was in
    Richmond)."""
    if r.source.get("year") != "text" or not r.year or r.year == label.year or not r.city:
        return label
    other = conferences.Label(label.series, r.year)
    there = conferences.venue(other).get("city", "")
    if there and _same_place(r.city, there) and not _same_place(
            r.city, conferences.venue(label).get("city", "")):
        out.changes.append(f"conference corrected to the year and place written: {label.text} "
                           f"→ {other.text} ({r.city}, {r.year})")
        r.put("conference", other.text, "JACoW conference list")
        return other
    return label


def _paper_of_this_conference(r: Ref, out: Outcome) -> None:
    """The paper ID of a paper of the conference being edited, from its own list:
    added when the reference has none, corrected when the one written is another
    paper's ("paper TUPR61" for the paper listed as TUPR56)."""
    first = r.authors[0] if r.authors else None
    code = conferences.paper_code(r.title, (first.family or first.literal) if first else "")
    if not code or code == r.paper_id:
        return
    if not r.paper_id:
        r.put("paper_id", code, "the conference's paper list")
        out.changes.append(f"paper ID added from the conference's paper list: {code}")
    elif not conferences.listed_as(r.paper_id, r.title):
        out.changes.append(f"paper ID corrected from the conference's paper list: "
                           f"{r.paper_id} → {code}")
        r.put("paper_id", code, "the conference's paper list")


def _conference_record(r: Ref, out: Outcome, message: dict) -> None:
    """A non-JACoW conference paper: Crossref's event gives place and month."""
    event = message.get("event") or {}
    loc = str(event.get("location") or "")
    if loc and not r.country:
        from src.annexb.places import country, state
        bits = [b.strip() for b in loc.split(",") if b.strip()]
        land = country(bits[-1]) if bits else ""
        if land:
            _set(r, out, "country", land, "Crossref")
            if len(bits) >= 3 and state(bits[-2], land):
                _set(r, out, "state", state(bits[-2], land), "Crossref")
                _set(r, out, "city", bits[-3], "Crossref")
            elif len(bits) >= 2:
                _set(r, out, "city", bits[-2], "Crossref")
    start = (event.get("start") or {}).get("date-parts") or [[]]
    if start and len(start[0]) >= 2 and not r.month:
        _set(r, out, "month", MONTHS[int(start[0][1]) - 1], "Crossref")
        if not r.year:
            _set(r, out, "year", str(start[0][0]), "Crossref")
    pages = _record_pages(message)
    if pages and not r.pages:
        _set(r, out, "pages", pages, "Crossref")


# ---------------------------------------------------------------------------
# Journal articles and the rest
# ---------------------------------------------------------------------------

def _plain_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value.split("-")[0])


def record_is_this(r: Ref, message: dict) -> bool:
    """The DOI's record is surely the work the reference describes: the titles agree
    (or, with no title written, the volume and first page do), and so do the first
    authors' family names when both name one."""
    from src.refcheck.doi import title_similarity

    title = re.sub(r"<[^>]+>", "", " ".join(message.get("title") or []))
    if r.title:
        if not title or title_similarity(r.title, title) < 0.8:
            return False
    else:
        volume = str(message.get("volume") or "")
        page = str(message.get("page") or message.get("article-number") or "")
        if not (r.volume and r.volume == volume and r.pages and page and
                _digits(r.pages) == _digits(page)):
            return False
    names = _record_authors(message)
    if r.authors and names:
        a, b = r.authors[0].key(), names[0].key()
        return bool(a and b) and (a == b or a in b or b in a)
    return True


#: Kinds a journal article's record overrules: the author called it a paper in
#: proceedings or a chapter, and the record says it is an article in a journal.
_REROUTED_TO_JOURNAL = ("conference", "book_chapter")


def _kind_by_record(r: Ref, out: Outcome, message: dict) -> None:
    """The DOI's record says what the work is. A journal article read as a paper in
    proceedings ("in Proc. IPAC’23, p. 052006, 2023. doi:10.1088/1742-6596/2687/5/052006",
    a paper of J. Phys.: Conf. Ser.) is written as the article it is: its journal,
    volume, page and year from the record, never the proceedings' pages beside the
    journal's DOI."""
    if message.get("type") != "journal-article" or r.category not in _REROUTED_TO_JOURNAL:
        return
    full = " ".join(message.get("container-title") or [])
    short = " ".join(message.get("short-container-title") or [])
    if not (full or short):
        return
    was = (r.proceedings or (f"Proc. {r.conference}" if r.conference else "")
           if r.category == "conference" else r.book)
    r.category = "journal"
    out.category = "journal"
    for name in ("conference", "proceedings", "book", "editors", "publisher", "paper_id",
                 "city", "state", "country", "month", "day", "pages", "volume", "issue",
                 "journal", "journal_written", "status"):
        setattr(r, name, [] if name == "editors" else "")
        r.source.pop(name, None)
    issued = (message.get("issued") or message.get("published") or {}).get("date-parts") or [[]]
    if issued and issued[0]:
        year = str(issued[0][0])
        if r.year and r.year != year:
            out.changes.append(f"year corrected from Crossref: {r.year} → {year}")
        r.put("year", year, "Crossref")
    out.changes.append(f"written as a journal article: the DOI's record is an article in "
                       f"{full or short}" + (f", not a paper in {was}" if was else ""))


def _record_name(names) -> str:
    # (the first name only: AIP adds the volume's own title, "AIP Conference Proceedings",
    # "SEVENTH INT. SYMP. ON NEGATIVE IONS …")
    first = (names[:1] if isinstance(names, list) else [names or ""])
    name = re.sub(r"\s*\*\s*", " ", html.unescape(" ".join(str(x) for x in first))).strip()
    # "Journal of large-scale research facilities JLSRF": the name, not its acronym too
    tail = re.fullmatch(r"(.*\S)\s+\(?([A-Z]{2,})\)?", name)
    if tail:
        words = [w for w in re.split(r"[\s\-]+", tail.group(1))
                 if w.lower() not in ("of", "and", "the", "for", "in", "on", "&")]
        if "".join(w[0] for w in words if w).upper() == tail.group(2):
            name = tail.group(1)
    return name


def _with_section(journal: str, name: str) -> bool:
    """*name* (a record's) is *journal* with a section or a subtitle after it: "Appl. Phys.
    B" in "Appl. Phys. B: Lasers Opt.", "Chaos" in "Chaos: An Interdisciplinary Journal of
    Nonlinear Science", "PoS" in "… — PoS(EPS-HEP2023)" — the same journal."""
    written = re.escape(journal.strip().rstrip("."))
    return bool(written and name and re.search(rf"(?:^|[\s—–-]){written}\.?\s*[:(]", name))


def _counted(pages: str) -> bool:
    """"1-5", "1-12": the pages of the article counted from one, as records of
    article-numbered papers give them (IEEE, SPIE)."""
    return bool(re.fullmatch(r"1\s*-\s*\d{1,3}", pages))


def _record_pages(message: dict) -> str:
    """The record's pages as Appendix B prints them: the article number, when the record
    has one and its pages only count the article's own ("1-5" of article 4001105)."""
    pages = str(message.get("page") or "").replace("–", "-").replace("--", "-")
    article = str(message.get("article-number") or "")
    if article and (not pages or _counted(pages)):
        return article
    return pages


def _fills_issue_and_month() -> bool:
    """REFERENCE_ISSUE_MONTH (on unless set to false): a journal article's issue and
    month, which Appendix B prints when known, are filled from its DOI's record."""
    import os
    return os.environ.get("REFERENCE_ISSUE_MONTH", "true").strip().lower() not in (
        "0", "false", "no", "off")


def _issue_and_month(r: Ref, out: Outcome, message: dict) -> None:
    """The issue ("no. 3") and the month of the record that is surely this paper's, when
    the reference gives none. The month is the record's date of issue, and only of the
    year the reference prints (an article online in Dec. 2017 and printed in 2018 has no
    month of 2018 in its record)."""
    issue = str(message.get("issue") or (message.get("journal-issue") or {}).get("issue") or "")
    issue = re.sub(r"\b0+(?=\d)", "", issue.replace("–", "-").strip())      # "03" is no. 3
    if issue and not r.issue and re.fullmatch(r"\d+(?:[-/]\d+)?", issue):
        r.put("issue", issue, "Crossref")
        out.changes.append(f"issue {issue} added from Crossref")
    if r.month or not r.year:
        return
    for key in ("issued", "published-print", "published"):
        parts = (message.get(key) or {}).get("date-parts") or [[]]
        if parts and len(parts[0]) >= 2 and str(parts[0][0]) == r.year and \
                1 <= int(parts[0][1]) <= 12:
            r.put("month", MONTHS[int(parts[0][1]) - 1], "Crossref")
            return                    # ("month … added from Crossref" is said by complete())


def _journal_record(r: Ref, out: Outcome, message: dict, *, sure: bool = False) -> None:
    from src.refcheck.doi import title_similarity

    title = " ".join(message.get("title") or [])
    same = sure or bool(r.title and title and title_similarity(r.title, title) >= 0.8)
    if title and not r.title:
        from src.annexb.engine import _sentence_case
        r.put("title", _sentence_case(re.sub(r"<[^>]+>", "", title))[0], "Crossref")
        out.changes.append(f"title added from Crossref: “{r.title}”")
        same = True
    fixed = False
    for name, value in (("volume", str(message.get("volume") or "")),
                        ("pages", _record_pages(message))):
        if not value:
            continue
        old = getattr(r, name)
        if name == "pages" and old and _counted(value):
            continue                  # "pp. 1-5" may count the article's own pages (IEEE,
            #                           SPIE): no word against the article number written
        if not old:
            _set(r, out, name, value, "Crossref")
        elif same and re.sub(r"\D", "", old.split("-")[0]) != re.sub(r"\D", "", value.split("-")[0]):
            out.changes.append(f"{name} corrected from Crossref: {old} → {value}")
            _set(r, out, name, value, "Crossref", replace=True)
            fixed = True
        elif same and name == "pages" and "-" not in old and "-" in value and \
                value.split("-")[0] != value.split("-")[1]:
            # the first page written, the record's range: "p. 1881" → "pp. 1881-1891"
            out.changes.append(f"pages completed from Crossref: {old} → {value}")
            _set(r, out, name, value, "Crossref", replace=True)
    issued = (message.get("issued") or message.get("published") or {}).get("date-parts") or [[]]
    if issued and issued[0] and not r.year:
        _set(r, out, "year", str(issued[0][0]), "Crossref")
    printed = _print_year(message)
    if same and printed and r.year and r.year != printed and (
            fixed or any(c.startswith("DOI corrected") for c in out.changes)):
        # the volume and pages written were another paper's (or the DOI was): so is the
        # year that goes with them
        out.changes.append(f"year corrected from Crossref: {r.year} → {printed}")
        _set(r, out, "year", printed, "Crossref", replace=True)
    if same and _fills_issue_and_month():
        _issue_and_month(r, out, message)
    # the journal: Annex C / ISO 4 from the record's full title when the author's is unknown
    # (as the publishers' records write it: "Vac. Sci. &amp; Technol.", "Oncol.*Biol.*Phys.")
    full = _record_name(message.get("container-title"))
    short = _record_name(message.get("short-container-title"))
    if any(_with_section(mine, name) for mine in (r.journal, r.journal_written) if mine
           for name in (full, short)):
        full = short = ""             # "Chaos", not "Chaos: An Interdisciplinary Journal …"
    known = bool(r.journal) and r.source.get("journal") not in ("text", "")
    if (full or short) and (not known or sure):
        if not r.journal_written and full:
            r.journal_written = full
        abbr, source, note = journals.abbreviate(full or short, record_short=short)
        # a journal the author named and the lists know is replaced only when the record,
        # surely this paper's, names another journal ("Phys. Rev. ST Accel. Beams" for a
        # 10.1103/PhysRevAccelBeams DOI is Phys. Rev. Accel. Beams), never for the same
        # journal written another way
        if any(_with_section(mine, abbr) for mine in (r.journal, r.journal_written) if mine):
            abbr = ""                 # "Appl. Phys. B", not "Appl. Phys. B: Lasers Opt."
            # the record's journal, written short: no "check its abbreviation" note
            out.problems = [p for p in out.problems if p.code != "REF-JOURNAL"]
        if abbr and source and (not known or _plain_name(abbr) != _plain_name(r.journal)):
            if known:
                out.changes.append(f"journal corrected from the DOI's record: {r.journal} → "
                                   f"{abbr} (“{full or short}”)")
            elif r.journal and r.journal != abbr:
                out.changes.append(f"journal written {abbr} ({source}, from the DOI's record "
                                   f"“{full or short}”)")
            r.put("journal", abbr, source)
            out.problems = [p for p in out.problems if p.code != "REF-JOURNAL"]
    if same or r.et_al:
        _expand_et_al(r, out, _record_authors(message), "Crossref")


def _print_year(message: dict) -> str:
    """The year of the printed volume (an article online in 2017 is in the Jan. 2018 issue)."""
    for key in ("published-print", "issued", "published"):
        parts = (message.get(key) or {}).get("date-parts") or [[]]
        if parts and parts[0] and parts[0][0]:
            return str(parts[0][0])
    return ""


def _book_record(r: Ref, out: Outcome, message: dict) -> None:
    place = str(message.get("publisher-location") or "")
    if place and not r.country:
        from src.annexb.places import country, state
        bits = [b.strip() for b in place.split(",") if b.strip()]
        land = country(bits[-1]) if bits else ""
        if land:
            _set(r, out, "country", land, "Crossref")
            if len(bits) >= 2:
                st = state(bits[-2], land) if len(bits) >= 3 else ""
                if st:
                    _set(r, out, "state", st, "Crossref")
                    _set(r, out, "city", bits[-3], "Crossref")
                else:
                    _set(r, out, "city", bits[-2], "Crossref")
    if message.get("publisher") and not r.publisher:
        _set(r, out, "publisher", str(message["publisher"]), "Crossref")
    if r.category == "book_chapter":
        pages = str(message.get("page") or "").replace("–", "-")
        if pages and not r.pages:
            _set(r, out, "pages", pages, "Crossref")
        container = " ".join(message.get("container-title") or [])
        if container and not r.book:
            _set(r, out, "book", container, "Crossref")
    issued = (message.get("issued") or {}).get("date-parts") or [[]]
    if issued and issued[0] and not r.year:
        _set(r, out, "year", str(issued[0][0]), "Crossref")


def canonical_case(doi: str, message: dict | None) -> str:
    """A DOI in its registered capitals (registries answer in lower case)."""
    if not message:
        return doi
    link = str(((message.get("resource") or {}).get("primary") or {}).get("URL") or "")
    k = link.lower().find(doi.lower())
    if k >= 0:
        return link[k:k + len(doi)]
    if doi.lower().startswith("10.1109/"):
        return "10.1109/" + doi[8:].upper()
    return doi


def _record_of(r: Ref, message: dict | None, paper):
    """The record of the paper the reference cites, now that the checks have settled
    which it is: its DOI's (Crossref, DataCite), else refs.jacow.org's entry; None when the
    record is of the book or the volume that holds it ("Hamiltonian Systems with Three or
    More Degrees of Freedom" for a chapter's DOI)."""
    from src.annexb.record_diff import Record
    from src.refcheck import doi as registry

    record = None
    if r.doi:
        work = registry.lookup(r.doi)
        if isinstance(work, registry.Work) and work.title:
            title = work.title
            subtitle = " ".join((message or {}).get("subtitle") or [])
            if subtitle and subtitle.lower() not in title.lower():
                title = f"{title}: {subtitle}"
            record = Record(title, list(work.persons), work.source or "DOI")
    elif paper is not None and paper.title:
        names, _, ok = parse_authors(", ".join(paper.authors))
        record = Record(paper.title, [(n.family, n.given) for n in names if n.family] if ok
                        else [], "refs.jacow.org", complete=not paper.et_al)
    if record is None:
        return None
    from src.refcheck.doi import content_words
    around = content_words(" ".join((r.book, r.proceedings, r.journal_written, r.journal)))
    words = content_words(record.title)
    if words and words <= around and not words <= content_words(r.title):
        return None
    return record


def complete(p: Parsed, out: Outcome, *, llm: bool | None = None) -> None:
    r = out.ref
    before = r.copy()
    _check_doi(r, out)
    asked = r.doi
    message = crossref_message(r.doi) if r.doi else None
    sure = bool(message) and record_is_this(r, message or {})
    if message and sure:
        _kind_by_record(r, out, message)
    paper = None
    if r.category in ("conference", "conference_unpublished", "conference_current"):
        paper = _conference(r, out)
    if r.doi != asked:
        message = crossref_message(r.doi) if r.doi else None
        sure = bool(message) and record_is_this(r, message or {})
    if message and r.doi == r.doi.lower():
        r.doi = canonical_case(r.doi, message)
        out.changes = [c.replace(c[c.lower().find(r.doi.lower()):][:len(r.doi)], r.doi)
                       if r.doi.lower() in c.lower() else c for c in out.changes]
    if message:
        kind = message.get("type", "")
        if r.category == "conference" or (kind == "proceedings-article" and
                                          r.category == "conference"):
            _conference_record(r, out, message)
        elif r.category in ("journal", "accepted"):
            _journal_record(r, out, message, sure=sure)
        elif r.category in ("book", "book_chapter"):
            _book_record(r, out, message)
    for name in ("city", "state", "country", "month", "year", "pages", "volume", "paper_id"):
        old, new = getattr(before, name), getattr(r, name)
        if name == "paper_id" and (r.doi or r.category != "conference"):
            continue                              # not printed with a DOI
        if new and not old:
            out.changes.append(f"{name.replace('_', ' ')} {new} added from "
                               f"{r.source.get(name, 'a registry')}")
    if r.doi:
        # a possible DOI offered before the paper's own was found is that DOI: said once
        out.problems = [p for p in out.problems if not (
            p.code == "REF-DOI-POSSIBLE" and f"possibly {r.doi.lower()}" in p.message.lower())]
    from src.annexb.record_diff import compare
    compare(r, out, _record_of(r, message, paper))


__all__ = ["complete", "crossref_message"]
