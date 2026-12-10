"""JACoW conferences: their labels, where and when they were held, and their papers.

* A label written any way ("IPAC2021", "IPAC 2024", "IPAC ‘24", "Linac’24", "PAC99") is
  read as its series and year and written as Appendix B does: "IPAC’21", "LINAC’24".
* Where and when: the JACoW conference list (zhichu/JACoW-bib, cached by the formatter),
  311 conferences with city, state, country and month.
* A paper: refs.jacow.org, JACoW's own reference database, gives the full author list,
  title, conference, place, date, paper ID, pages and DOI of every published paper.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

#: Series as JACoW writes them.
SERIES = {s.lower(): s for s in (
    "IPAC NAPAC LINAC FEL IBIC ICALEPCS ICAP SRF HB COOL ECRIS PCaPAC SAP RuPAC Cyclotrons "
    "EPAC PAC APAC DIPAC BIW MEDSI ERL FLS HIAT eeFACT EAAC ECLOUD HBEB HF IWBS NAC NB NSS PSC "
    "SOFE TUL XB BLT BIWB EIC MOPAC IBIC").split()}
SERIES["na-pac"] = "NAPAC"
SERIES["napac"] = "NAPAC"

_SERIES_RE = "|".join(sorted((re.escape(s) for s in SERIES), key=len, reverse=True))
#: "IPAC’23", "IPAC'23", "IPAC 2023", "IPAC2023", "IPAC-23", "IPAC ‘24", "PAC99".
LABEL_RE = re.compile(rf"(?<![\w-])({_SERIES_RE})\s*[-'’‘`´]?\s*[‘’']?\s*((?:19|20)\d{{2}}|\d{{2}})"
                      rf"(?![\w])", re.I)


@dataclass
class Label:
    series: str
    year: str           # four digits

    @property
    def text(self) -> str:
        return f"{self.series}’{self.year[2:]}"

    @property
    def doi_id(self) -> str:
        """The conference part of its DOIs as JACoW registered them: IPAC2024,
        eeFACT2016, CYCLOTRONS2022."""
        return f"{jacow_series(self.series, self.year)}{self.year}"


#: Editions whose DOIs JACoW registered with the series in its own capitals
#: (the landing pages: jacow.org/eefact2016/doi/JACoW-eeFACT2016-THS2H3.html);
#: every other edition is in capitals, as Appendix B writes
#: "doi:10.18429/JACoW-CYCLOTRONS2022-PAPERID" (and RUPAC2018 is too).
_MIXED_CASE_DOIS = {("Cyclotrons", "2016"), ("Cyclotrons", "2019"), ("eeFACT", "2016"),
                    ("eeFACT", "2018"), ("eeFACT", "2022"), ("RuPAC", "2016"), ("RuPAC", "2021"),
                    ("PCaPAC", "2016"), ("PCaPAC", "2018"), ("PCaPAC", "2022")}
_CAPITAL_DOIS = {("RuPAC", "2018"), ("Cyclotrons", "2022")}


def jacow_series(name: str, year: str, written: str = "") -> str:
    """The series *name* ("EEFACT", "rupac") of a DOI of its *year*'s edition as
    JACoW registered it: "eeFACT" for eeFACT2016, "RUPAC" for RuPAC2018. For an
    edition not on record, the author's *written* capitals when they are one of
    the two forms ("RuPAC", "RUPAC"), else capitals."""
    canonical = SERIES.get(name.lower(), name)
    if (canonical, year) in _MIXED_CASE_DOIS:
        return canonical
    if written and written in (canonical, canonical.upper()) and \
            (canonical, year) not in _CAPITAL_DOIS:
        return written
    return canonical.upper()


#: Long names -> series, for "presented at the 6th International Particle Accelerator Conference".
#: "Particle Accelerator Conf", "Particle Accelerators Conference", "Part. Accel. Conf.",
#: "Particle Acc. Conf." — written out, abbreviated, or with a plural.
_PART_ACCEL_CONF = r"Part(?:icles?|\.)\s*Acc(?:elerators?|el\.?|\.)?\s*Conf"
LONG_NAMES = (
    (r"N(?:orth|\.)\s*Amer(?:ican|\.)\s*" + _PART_ACCEL_CONF, "NAPAC"),
    (r"Int(?:ernational|l\.?|\.)\s*" + _PART_ACCEL_CONF, "IPAC"),
    (r"Eur(?:opean|\.)\s*" + _PART_ACCEL_CONF, "EPAC"),
    (r"Asian\s*" + _PART_ACCEL_CONF, "APAC"),
    (r"Russ(?:ian|\.)\s*" + _PART_ACCEL_CONF, "RuPAC"),
    (_PART_ACCEL_CONF, "PAC"),
    (r"Linear\s+Accelerator\s+Conf|\bLinac\s+Conf", "LINAC"),
    (r"Free[\s-]+Electron\s+Laser\s+Conf", "FEL"),
    (r"International\s+Beam\s+Instrumentation\s+Conf", "IBIC"),
    (r"Beam\s+Instrumentation\s+Workshop", "BIW"),
    (r"Accelerator\s+and\s+Large\s+Experimental\s+Physics\s+Control", "ICALEPCS"),
    (r"Computational\s+Accelerator\s+Physics", "ICAP"),
    (r"RF\s+Supercond(?:uctivity|\.)?", "SRF"),
    (r"High[\s-]+Intensity,?\s+(?:and\s+)?High[\s-]+Brightness\s+Hadron\s+Beams", "HB"),
    (r"Workshop\s+on\s+Beam\s+Cooling", "COOL"),
    (r"Cyclotrons\s+and\s+their\s+Applications", "Cyclotrons"),
    (r"Heavy\s+Ion\s+Accelerator\s+Technology", "HIAT"),
    (r"Energy\s+Recovery\s+Linac", "ERL"),
    (r"Future\s+Light\s+Sources", "FLS"),
    (r"Electron\s+Cyclotron\s+Resonance\s+Ion\s+Sources", "ECRIS"),
    (r"Mechanical\s+Engineering\s+Design\s+of\s+Synchrotron", "MEDSI"),
)


def series_from_name(name: str) -> str:
    for pattern, series in LONG_NAMES:
        if re.search(pattern, name, re.I):
            return series
    return ""


def _label_of(series: str, year: str) -> Label | None:
    series = SERIES.get(series.lower(), series)
    if len(year) == 2:
        year = ("19" if int(year) > 60 else "20") + year
    if not 1960 <= int(year) <= 2040:
        return None
    if series == "PAC" and int(year) >= 2016:
        series = "NAPAC"              # the Particle Accelerator Conference became NA-PAC
    return Label(series, year)


_YEAR_SERIES_RE = re.compile(rf"(?<![\w-])((?:19|20)\d{{2}})\s+(?:IEEE\s+)?({_SERIES_RE})(?![\w])", re.I)
_SERIES_YEAR_RE = re.compile(rf"(?<![\w-])({_SERIES_RE})\s*(?:Conf(?:erence|\.)?\s*)?"
                             rf"(?:\(\s*((?:19|20)\d{{2}})\s*\)|((?:19|20)\d{{2}}))(?![\w])", re.I)
_BARE_SERIES_RE = re.compile(rf"(?:Proc\.?\s*)?(?:of\s+(?:the\s+)?)?({_SERIES_RE})"
                             rf"(?:\s*\([^()]*\))?\.?", re.I)


def label_from_name(name: str, year: str = "") -> Label | None:
    """The label of a conference written out: "1991 IEEE Particle Accelerator Conf" →
    PAC’91, "Linac Conf. 1981" → LINAC’81, "EPAC (2000)" → EPAC’00, "1997 PAC" → PAC’97,
    "2022 N. Amer. Part. Accel. Conf." → NAPAC’22; *year* (the reference's) when the
    name has none ("Proc. eeFACT", 2016)."""
    found = label_in(name)
    if found:
        return found[0]
    m = _YEAR_SERIES_RE.search(name)
    if m:
        return _label_of(m.group(2), m.group(1))
    m = _SERIES_YEAR_RE.search(name)
    if m:
        return _label_of(m.group(1), m.group(2) or m.group(3))
    years = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", name)
    when = years[0] if len(set(years)) == 1 else year
    series = series_from_name(name)
    if not series:
        bare = _BARE_SERIES_RE.fullmatch(name.strip())
        series = SERIES[bare.group(1).lower()] if bare else ""
    return _label_of(series, when) if series and when else None


def label_in(text: str) -> tuple[Label, int, int] | None:
    """The first conference label in *text*: (label, start, end)."""
    for m in LABEL_RE.finditer(text):
        series = SERIES[m.group(1).lower()]
        year = m.group(2)
        if len(year) == 2:
            year = ("19" if int(year) > 60 else "20") + year
        if not 1960 <= int(year) <= 2040:
            continue
        # "HB 2" in "HB 2021" is fine; "PAC 1" (a page) is not a label
        return Label(series, year), m.start(), m.end()
    return None


# ---------------------------------------------------------------------------
# Where and when
# ---------------------------------------------------------------------------

_connector = None
_connector_lock = threading.Lock()


def _jacow_list():
    global _connector
    with _connector_lock:
        if _connector is None:
            from jacow_formatter.cache import SqliteCache
            from jacow_formatter.connectors import JacoWConnector

            from src.references import cache_dir, formatter_config
            _connector = JacoWConnector(SqliteCache(cache_dir() / "lookups.sqlite"),
                                        formatter_config())
    return _connector


def venue(label: Label) -> dict:
    """{city, state, country, month} of a JACoW conference, or {} if it is not listed."""
    try:
        meta = _jacow_list().lookup(label.series, label.year) or {}
    except Exception:  # noqa: BLE001 — no list, no venue
        log.debug("ignored", exc_info=True)
        return {}
    out = {k: str(meta[k]) for k in ("city", "state", "country", "month") if meta.get(k)}
    if out.get("city") == "New York City":
        out["city"] = "New York"
    if out.get("month") and not out["month"].endswith(".") and out["month"] != "May":
        out["month"] += "."
    return out


# ---------------------------------------------------------------------------
# refs.jacow.org
# ---------------------------------------------------------------------------

@dataclass
class Paper:
    """One paper as refs.jacow.org lists it."""
    authors: list[str] = field(default_factory=list)   # "A. Alpha" as written there
    et_al: bool = False
    title: str = ""
    label: Label | None = None
    proceedings: str = ""
    city: str = ""
    state: str = ""
    country: str = ""
    month: str = ""
    year: str = ""
    paper_id: str = ""
    pages: str = ""
    doi: str = ""


_REFDB = "https://refs.jacow.org/internal/text"
_GARBLED = re.compile(r"[?¿\ufffd]|Ã.|Â|â€")    # mojibake in some records' names


def _parse_refdb(name: str, doi: str) -> Paper | None:
    text = html.unescape(re.sub(r"</?em>", "", name)).strip()
    m = re.match(r"(?P<authors>.*?),\s*“(?P<title>.+)”,\s*in\s+(?P<proc>Proc\..*?\((?P<label>[^)]+)\))"
                 r",\s*(?P<rest>.*)$", text)
    if not m:
        return None
    p = Paper(title=m.group("title").strip().rstrip(","), proceedings=m.group("proc"), doi=doi)
    from src.annexb.names import split_et_al
    authors, p.et_al = split_et_al(m.group("authors"))
    p.authors = [a.strip() for a in re.split(r",\s*(?:and\s+)?|\s+and\s+", authors) if a.strip()]
    if _GARBLED.search(authors):
        p.authors, p.et_al = [], False      # the list's own characters are broken: never copy them
    found = label_in(m.group("label"))
    p.label = found[0] if found else None
    rest = m.group("rest").rstrip(".")
    pm = re.search(r"\bpp?\.\s*(\d[\w]*(?:\s*[-–]\s*\d[\w]*)?)", rest)
    if pm and "XX" not in pm.group(1):
        p.pages = re.sub(r"\s*[-–]\s*", "-", pm.group(1))
    im = re.search(r"\bpaper\s+([A-Z0-9]+)", rest)
    if im:
        p.paper_id = im.group(1)
    elif doi:
        dm = re.search(r"-([A-Z0-9]+)$", doi, re.I)
        p.paper_id = dm.group(1).upper() if dm else ""
    dm = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?"
                   r"(?:\s*[-–]\s*(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?)?)\s+"
                   r"((?:19|20)\d{2})", rest)
    if dm:
        p.month, p.year = dm.group(1), dm.group(2)
        place = [x.strip() for x in rest[:dm.start()].split(",") if x.strip()]
        from src.annexb.places import country, state
        if place:
            p.country = country(place[-1]) or place[-1]
            if len(place) >= 3 and state(place[-2], p.country):
                p.state, p.city = state(place[-2], p.country), place[-3]
            elif len(place) >= 2:
                p.city = place[-2]
    return p


def refdb_search(query: str, limit: int = 8) -> list[Paper] | None:
    """Papers refs.jacow.org finds for *query*, or None when it does not answer."""
    from src.refcheck import doi as registry

    query = re.sub(r"\s+", " ", query).strip()
    if len(query) < 8:
        return []
    answer = registry._get(_REFDB, params={"query": query[:200]}, service="refs.jacow.org")
    if answer is registry.UNREACHABLE:
        return None
    status, body = answer
    if status != 200 or not isinstance(body, dict):
        return []
    out = []
    for item in (body.get("query") or [])[:limit]:
        paper = _parse_refdb(str(item.get("name") or ""), str(item.get("doi") or "").strip())
        if paper:
            out.append(paper)
    return out


def find_paper(title: str, label: Label | None = None, paper_id: str = "",
               doi: str = "") -> Paper | None:
    """The JACoW paper this reference cites, if refs.jacow.org has it and agrees."""
    from src.refcheck.doi import title_similarity

    candidates: list[Paper] = []
    for query in (title, f"{title} {label.text}" if label else ""):
        if not query:
            continue
        found = refdb_search(query)
        if found:
            candidates += found
        if candidates:
            break
    best, score = None, 0.0
    for paper in candidates:
        if doi and paper.doi and paper.doi.lower() == doi.lower():
            return paper
        if label and paper.label and (paper.label.series.lower() != label.series.lower()
                                      or paper.label.year != label.year):
            continue
        if paper_id and paper.paper_id and paper.paper_id.upper() != paper_id.upper():
            continue
        similar = title_similarity(title, paper.title) if title else 0.0
        if similar > score:
            best, score = paper, similar
    need = 0.85 if (label or paper_id) else 0.93
    return best if best is not None and score >= need else None


# ---------------------------------------------------------------------------
# The conference the paper being prepared belongs to
# ---------------------------------------------------------------------------

#: Set while a paper is prepared (src.workflow.prescreen). A reference to
#: another paper of the same conference is Appendix B's kind 3, "…, presented
#: at IPAC’25, Taipei, Taiwan, Jun. 2025, paper MOAB01, this conference." — its
#: proceedings are not out yet, so it is neither "in Proc." nor "unpublished".
#: Without it the reference engine could only tell when the author had written
#: "this conference" themselves (IPAC'24: 84 such corrections by the editors in
#: the first 133 papers, none suggested).
_CURRENT: ContextVar[Label | None] = ContextVar("current_conference", default=None)

#: Overrides everything else: AIAGENT_CONFERENCE="IPAC'24".
CONFERENCE_ENV = "AIAGENT_CONFERENCE"


def current() -> Label | None:
    """The conference of the paper being prepared, if it is known."""
    return _CURRENT.get()


#: The papers of the current conference, (code, title, authors), as its
#: ``index.json`` lists them: the paper ID of "…, this conference" by its title.
_PAPERS: ContextVar[tuple[tuple[str, str, tuple[str, ...]], ...]] = ContextVar(
    "current_papers", default=())


@contextmanager
def at_conference(label: Label | None, papers=()):
    """Prepare a paper of *label*'s conference within this block; *papers* are its
    papers, (code, title, authors), as :func:`papers_of` reads them."""
    token = _CURRENT.set(label)
    listed = _PAPERS.set(tuple(papers or ()))
    try:
        yield label
    finally:
        _PAPERS.reset(listed)
        _CURRENT.reset(token)


def _title_key(text: str) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", text)
    text = re.sub(r"\\[a-zA-Z]+\s*|[{}$]", " ", text)        # LaTeX commands and braces
    return re.sub(r"\s+", " ", re.sub(r"[^0-9a-z]+", " ", text.lower())).strip()


def _family_key(name: str) -> str:
    return _title_key(name).split(" ")[-1] if name.strip() else ""


_MERGED: dict[int, tuple] = {}


def _merged(papers: tuple) -> tuple:
    """*papers* without the student poster session's copies: SUPC009 "First
    FCC-ee lattice design with nested magnets" is the paper WEPR10 (its
    proceedings code), listed again for the Sunday session."""
    import difflib

    if id(papers) in _MERGED and _MERGED[id(papers)][0] is papers:
        return _MERGED[id(papers)][1]
    regular = [p for p in papers if not p[0].startswith("SU")]
    by_key: dict[str, list] = {}
    for p in regular:
        by_key.setdefault(_title_key(p[1]), []).append(p)
    keep = list(regular)
    for code, title, authors in papers:
        if not code.startswith("SU"):
            continue
        key, families = _title_key(title), {_family_key(a) for a in authors}
        same = [p for p in by_key.get(key, ()) if families & {_family_key(a) for a in p[2]}]
        if not same:
            same = [p for p in regular if families & {_family_key(a) for a in p[2]} and
                    difflib.SequenceMatcher(None, key, _title_key(p[1])).ratio() >= 0.9]
        if not same:
            keep.append((code, title, authors))      # only in the student session
    out = tuple(keep)
    _MERGED.clear()
    _MERGED[id(papers)] = (papers, out)
    return out


def listed_as(code: str, title: str) -> bool:
    """Whether the current conference lists paper *code* under a title like *title*
    (False when it does not list *code*)."""
    import difflib

    for listed_code, listed, _ in _PAPERS.get():
        if listed_code == code:
            return difflib.SequenceMatcher(None, _title_key(title),
                                           _title_key(listed)).ratio() >= 0.6
    return False


def paper_code(title: str, first_author: str = "") -> str:
    """The code ("TUPG44") of the current conference's paper titled *title*, or "".

    The title written in the reference must be the listed one, ignoring case,
    accents and punctuation, or within a few letters of it (ratio 0.92, with no
    other title as close) and then *first_author*'s family name ("Citterio")
    must be among the paper's authors. A reference to a talk under its working
    title ("RHIC operation in 2023" for "RHIC Au-Au operation at 100 GeV in
    Run 23") finds nothing: an ID is never guessed.
    """
    import difflib

    papers = _merged(_PAPERS.get())
    key = _title_key(title)
    if not papers or len(key) < 12:
        return ""
    exact = [code for code, listed, _ in papers if _title_key(listed) == key]
    if len(set(exact)) == 1:
        return exact[0]
    if exact:
        return ""
    words = set(key.split())
    scored = []
    for code, listed, authors in papers:
        other = _title_key(listed)
        if not other or len(words & set(other.split())) < len(words) // 2:
            continue
        matcher = difflib.SequenceMatcher(None, key, other, autojunk=False)
        if matcher.quick_ratio() < 0.92:
            continue
        scored.append((matcher.ratio(), code, authors))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 0.92 or (len(scored) > 1 and
                                             scored[1][0] > scored[0][0] - 0.04):
        return ""
    _, code, authors = scored[0]
    family = _family_key(first_author)
    if not family or family not in {_family_key(a) for a in authors}:
        return ""
    return code


def papers_of(folder: Path) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """The papers of the conference a submission *folder* belongs to, from the
    ``index.json`` of the folder holding the papers (as :func:`conference_of`
    finds it); () when there is none."""
    folder = Path(folder).resolve()
    root = folder.parent.parent if folder.name in ("original", "current") else folder.parent
    try:
        recorded = json.loads((root / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    listed = recorded.get("papers") if isinstance(recorded, dict) else None
    out = []
    for paper in listed if isinstance(listed, list) else ():
        if not isinstance(paper, dict):
            continue
        code, title = str(paper.get("code") or ""), str(paper.get("title") or "")
        persons = paper.get("persons")
        persons = persons if isinstance(persons, list) else []
        if code and title:
            out.append((code, title, tuple(str(x) for x in persons)))
    return tuple(out)


def is_current(text: str) -> bool:
    """Whether *text* ("IPAC'24", "Proc. IPAC2024") names the current conference."""
    here = _CURRENT.get()
    if here is None or not text:
        return False
    found = label_in(text)
    return bool(found) and (found[0].series.lower(), found[0].year) == (
        here.series.lower(), here.year)


def conference_of(folder: Path) -> Label | None:
    """The conference a submission *folder* belongs to, or None when nothing says.

    In order: :data:`CONFERENCE_ENV`; a ``conference`` in the ``index.json`` of
    the folder holding the papers; the name of that folder, or of the one above
    it ("IPAC24", "NAPAC2025.study", "NAPAC2026/papers"). A paper's own folder
    is never read: a paper code such as MOPAC01 looks like a label.
    """
    given = os.environ.get(CONFERENCE_ENV, "").strip()
    if given:
        found = label_in(given)
        return found[0] if found else None
    folder = Path(folder).resolve()
    # <root>/<CODE>/original (a download or study workspace), or <root>/<paper>.
    root = folder.parent.parent if folder.name in ("original", "current") else folder.parent
    try:
        recorded = json.loads((root / "index.json").read_text(encoding="utf-8"))
        found = label_in(str(recorded.get("conference") or "")) if isinstance(
            recorded, dict) else None
        if found:
            return found[0]
    except (OSError, ValueError):
        pass
    for name in (root.name, root.parent.name):
        found = label_in(name)
        if found:
            return found[0]
    return None


__all__ = ["Label", "label_in", "label_from_name", "jacow_series", "venue", "find_paper", "refdb_search", "Paper", "SERIES",
           "LABEL_RE", "at_conference", "conference_of", "current", "is_current", "paper_code",
           "papers_of", "listed_as"]
