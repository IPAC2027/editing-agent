"""Finding and correcting DOIs: look them up, check them against the reference, never guess.

What NAPAC'25's editors did to DOIs (2265 references, author's original
against their final version): they added one to 260 references that had none,
and corrected 19. The corrections were DOIs cut short (``10.1080/00295450.2021``,
``10.18429/JACoW-HIAT2025``), a part left out (``10.1103/.18.060702``), a typo in
a JACoW paper ID (``THCOBS02`` for ``THCOYBS02``), and another paper's DOI.

A DOI with a typo does not exist, or belongs to another paper, so the way to
correct one is the way to find a missing one: look the reference up by what
it says (title, first author, year, journal, volume, page) and take a DOI
only when its record agrees on all of them. A conference paper and the journal
article with the same title are different works with different DOIs; so are
two editions of a book. When two candidates agree equally, none is taken.

Sources, in order: a JACoW DOI built from the reference's conference and paper
ID (checked with DataCite), Crossref's bibliographic search, DataCite's search
of JACoW's prefix (10.18429), and doi.org to say whether a DOI exists at all.
Answers are cached in the agent's cache folder. A lookup that fails is
"unknown", never "the DOI is wrong".

When the strict search finds nothing, a looser one gives the closest record
(titles 75% alike, at most one thing disagreeing: a year, a page, the kind of
work, the publisher) as a *possible* DOI: always the editor's decision, with
what differs and any other close records named on the card.
"""

from __future__ import annotations

from typing import Any
import logging
import difflib
import html
import json
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from src.refcheck.model import names, split

log = logging.getLogger(__name__)

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]+")
_TIMEOUT = 10.0
_CACHE_DAYS = 30
_MISS_DAYS = 7


# ---------------------------------------------------------------------------
# A DOI's spelling, repaired without asking anyone
# ---------------------------------------------------------------------------

def clean(doi: str) -> str:
    """The DOI without what clung to it: LaTeX, punctuation, an encoded slash."""
    doi = doi.strip()
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)+", "", doi, flags=re.I)
    doi = doi.replace("%2F", "/").replace("%2f", "/")
    doi = re.sub(r"\\[A-Za-z]+.*$", "", doi)            # "\vskip3mm", "\vtop"
    doi = re.sub(r"\\+$", "", doi)
    doi = re.sub(r",\s*[A-Za-z]+$", "", doi)             # "…07622,journal"
    doi = re.sub(r"/(?:pdf|full|abstract|meta)$", "", doi, flags=re.I)
    doi = doi.rstrip(".,;:")
    while (doi.endswith(")") and doi.count("(") < doi.count(")")) or \
            (doi.endswith("]") and doi.count("[") < doi.count("]")):
        doi = doi[:-1].rstrip(".,;:")
    return doi


def written_dois(text: str) -> list[tuple[int, int, str]]:
    """(start, end, DOI as written) for each DOI in *text*; "10,1103/…" too."""
    found = []
    for m in re.finditer(r"10[.,]\d{4,9}/[^\s\"<>]+", text):
        raw = m.group(0)
        trimmed = raw.rstrip(".,;:")
        while trimmed.endswith(")") and trimmed.count("(") < trimmed.count(")"):
            trimmed = trimmed[:-1].rstrip(".,;:")
        found.append((m.start(), m.start() + len(trimmed), trimmed))
    return found


# ---------------------------------------------------------------------------
# What the reference says, and what a record says
# ---------------------------------------------------------------------------

def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _fold(text))


@dataclass
class Fields:
    title: str = ""
    surname: str = ""
    year: int | None = None
    volume: str = ""
    page: str = ""
    container: str = ""
    kind: str = ""
    jacow: tuple[str, str, str] | None = None    # (series, year, paper ID)
    conference: tuple[str, str] | None = None     # (series, year): "in Proc. IPAC'23"
    paper: str = ""                               # the paper ID as written: "WEPC035"
    papers: tuple[str, ...] = ()                  # every token that may be the paper ID
    arxiv: str = ""
    publisher: str = ""


@dataclass
class Work:
    doi: str
    title: str = ""
    surnames: list[str] = field(default_factory=list)
    year: int | None = None
    container: str = ""
    volume: str = ""
    page: str = ""
    type: str = ""
    source: str = ""
    publisher: str = ""
    article: str = ""      # the article number, when the record also gives pages ("1-9")
    #: the people among the authors, (family, given); never a group ("CERN Yellow Reports:
    #: Monographs", "The FCC Collaboration")
    persons: list[tuple[str, str]] = field(default_factory=list)


_PUBLISHERS = ("Wiley", "Springer", "World Scientific", "Elsevier", "CRC", "Cambridge University "
               "Press", "Oxford University Press", "Academic Press", "Addison-Wesley", "McGraw-Hill",
               "Prentice Hall", "Taylor & Francis", "IOP Publishing", "AIP Publishing", "Dover",
               "MIT Press", "Princeton University Press", "Pergamon", "North-Holland", "Birkhäuser")


def fields_of(text: str, kind: str = "") -> Fields:
    """Title, first author's surname, year, journal, volume and page, as written."""
    from src.refcheck.difficulty import kind_of
    from src.refcheck.rules import JACOW_DOI_RE, _conference_re, journal_span
    from src.refcheck.model import Context

    parts = split(text)
    f = Fields(kind=kind or kind_of(text))
    f.title = parts.get(parts.title).strip(" ,.")
    people, _ = names(text, parts.authors)
    if people:
        first = people[0].text
        m = re.match(r"([A-Z][\wÀ-ɏ'’\-]+),\s*[A-Z]\.", first)
        f.surname = m.group(1) if m else first.split()[-1]
    elif parts.authors:
        f.surname = re.split(r"[,\s]", parts.get(parts.authors).strip())[0]
    no_links = re.sub(r"https?://\S+|10[.,]\d{4,9}/\S+", " ", text)
    # Page numbers and ranges are not years ("pp. 1916-1919").
    no_pages = re.sub(r"\bpp?\.\s*[A-Z]?\d+(?:\s*[-\u2013]\s*[A-Z]?\d+)?", " ", no_links)
    no_pages = re.sub(r"\d+\s*[-\u2013]\s*\d+", " ", no_pages)
    years = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", no_pages[parts.rest[0]:] if parts.title
                       else no_pages)
    f.year = int(years[-1]) if years else None
    m = re.search(r"\bvol\.\s*(\d+)", text)
    if not m and parts.title:
        # "Phys. Rev. Lett. 104, 174801": the number right after the journal's name.
        m = re.search(r"[A-Za-z.]\s+(\d{1,4})\s*(?:\(\d+\))?\s*[,:]\s*(?:pp?\.\s*)?[A-Z]?\d",
                      no_links[parts.rest[0]:])
        if m and re.fullmatch(r"(?:19|20)\d{2}", m.group(1)):
            m = None                     # "Dec 2020, p. 124801": a year, not a volume
    f.volume = m.group(1) if m else ""
    m = re.search(r"\bpp?\.\s*([A-Z]?\d+)", text)
    f.page = m.group(1) if m else ""
    ctx = Context(text=text, parts=parts, kind=f.kind)
    span = journal_span(ctx)
    if span and not (f.volume and f.page):
        # The numbers right after the journal's name, with or without a title:
        # "Phys. Rev. ST Accel. Beams 2, 114202 (1999)", "… 2 (1999) 114202", "… 2:114202".
        after = text[span[1]:]
        m = re.match(r"\s*,?\s*(?:vol\.\s*)?(?P<vol>\d{1,4})\s*(?:\(\d{1,3}\))?\s*[,:]\s*"
                     r"(?:no\.\s*\d+\s*,\s*)?(?:pp?\.\s*)?(?P<page>[A-Z]?\d+)\b", after) or \
            re.match(r"\s*,?\s*(?P<vol>\d{1,4})\s*\((?:19|20)\d{2}\)\s*,?\s*"
                     r"(?:\d{1,3}\s*,\s*(?=[A-Z]?\d{3}))?"         # an issue: "19 (2024) 02, P02012"
                     r"(?:pp?\.\s*)?(?P<page>[A-Z]?\d+)\b", after)
        if m and not (re.fullmatch(r"(?:19|20)\d{2}", m.group("vol")) and
                      f.year == int(m.group("vol"))):
            f.volume = f.volume or m.group("vol")
            if not f.page and not re.fullmatch(r"(?:19|20)\d{2}", m.group("page")):
                f.page = m.group("page")
    if span:
        f.container = text[span[0]:span[1]]
    elif re.search(r"\bProc\b", text):
        m = re.search(r"\bProc\.?\s+(?:of\s+)?([^,]+)", text)
        f.container = ("Proc. " + m.group(1)) if m else "Proc."
    m = re.search(r"(?:\barXiv:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?"
                  r"/\d{7})", text, re.I)
    f.arxiv = m.group(1) if m else ""
    publisher = next((p for p in _PUBLISHERS if re.search(rf"\b{re.escape(p)}\b", text, re.I)), "")
    f.publisher = publisher
    journalish = re.search(r"\b(?:journal|rev|lett|trans|series)\b", _fold(f.container))
    if publisher and not f.volume and not journalish and \
            not re.search(r"\bProc\b|\bvol\.", text) and f.kind in ("", "web", "report", "book"):
        # "…, Wiley, New York, 1993": a book; with a quoted title, perhaps a chapter of one.
        f.kind = "book_chapter" if f.title and re.search(r"\bin\b|;", text[parts.rest[0]:]) \
            else "book"
    if not f.title and f.kind == "book" and parts.authors:
        # Annex B: "A. Alpha, Title of Book. Cambridge, MA, USA: MIT Press, 1986."
        rest = text[parts.authors[1]:].lstrip(" ,")
        m = re.match(r"(.+?)(?:\.\s|,\s*(?:\d+(?:st|nd|rd|th)\s+ed|[A-Z][a-z]+(?:,\s*[A-Z]{2})?"
                     r"(?:,\s*[A-Z][\w ]+)?:|" + "|".join(re.escape(x) for x in _PUBLISHERS) + r"))",
                     rest)
        if m and len(m.group(1).split()) >= 2:
            f.title = m.group(1).strip()
    # A JACoW paper: its conference and its paper ID make its DOI.
    jd = JACOW_DOI_RE.search(text)
    conf = _conference_re().search(text, parts.rest[0] if parts.title else 0)
    paper = None
    tokens: list[str] = []
    for candidate in re.finditer(r"\b(?:paper\s+)?([A-Z]{2,6}\d{1,3}[A-Z]{0,4}\d{0,3})\b(?=[,.\s)]|$)",
                                 text[parts.rest[0]:] if parts.title else text):
        token = candidate.group(1).upper()
        if conf and token.startswith(conf.group(1).upper()) and token[len(conf.group(1)):].isdigit():
            continue                     # "HB2023" is the conference, not the paper
        paper = paper or candidate
        tokens.append(token)
    year = conf.group(2) if conf else ""
    year = year if len(year) == 4 else (("19" if int(year) > 50 else "20") + year) if year else ""
    if conf:
        f.conference = (conf.group(1).upper(), year)
    if jd and jd.group(3):
        f.jacow = (jd.group(1), jd.group(2), jd.group(3))
    elif conf and paper and paper.group(1).upper() != conf.group(1).upper():
        f.jacow = (conf.group(1).upper(), year, paper.group(1).upper())
    if conf and paper and paper.group(1).upper() != conf.group(1).upper() and \
            not (jd and paper.group(1).upper() == (jd.group(3) or "").upper()):
        f.paper = paper.group(1).upper()          # (not the one in the author's DOI)
        f.papers = tuple(t for t in tokens if t != (jd.group(3) or "").upper()) if jd else tuple(tokens)
    return f


def _work_from_crossref(item: dict, source: str = "Crossref") -> Work:
    issued = (item.get("issued") or item.get("published") or {}).get("date-parts") or [[None]]
    year = issued[0][0] if issued and issued[0] else None
    return Work(
        doi=str(item.get("DOI", "")), title=" ".join(item.get("title") or []),
        surnames=[a.get("family") or a.get("name") or "" for a in item.get("author") or []],
        year=int(year) if isinstance(year, int) else None,
        container=html.unescape(" ".join(item.get("container-title") or [])),
        volume=str(item.get("volume") or ""), page=str(item.get("page") or
                                                        item.get("article-number") or ""),
        type=str(item.get("type") or ""), source=source,
        publisher=str(item.get("publisher") or ""),
        article=str(item.get("article-number") or ""),
        persons=[(str(a["family"]), str(a.get("given") or "")) for a in item.get("author") or []
                 if a.get("family")])


def _datacite_person(c: dict) -> tuple[str, str] | None:
    if c.get("nameType") == "Organizational":
        return None
    if c.get("familyName"):
        return str(c["familyName"]), str(c.get("givenName") or "")
    name = str(c.get("name") or "")
    # "Xu,Derong" (JACoW's records name no type): a person, unless the name is a group's
    if "," in name and (c.get("nameType") == "Personal" or not _GROUP_WORDS.search(name)):
        family, _, given = name.partition(",")
        return family.strip(), given.strip()
    return None


def _work_from_datacite(data: dict) -> Work:
    a = data.get("attributes") or {}
    creators = a.get("creators") or []
    container = (a.get("container") or {}).get("title") or ""
    if not container:
        for item in a.get("relatedItems") or []:
            container = (item.get("titles") or [{}])[0].get("title", "") or container
    return Work(
        doi=str(a.get("doi") or data.get("id") or ""),
        title=((a.get("titles") or [{}])[0] or {}).get("title", ""),
        surnames=[c.get("familyName") or (c.get("name") or "").split(",")[0] for c in creators],
        year=int(a["publicationYear"]) if str(a.get("publicationYear") or "").isdigit() else None,
        container=container, type=str((a.get("types") or {}).get("resourceTypeGeneral") or ""),
        source="DataCite",
        persons=[p for p in (_datacite_person(c) for c in creators) if p])


# ---------------------------------------------------------------------------
# Does the record belong to the reference?
# ---------------------------------------------------------------------------

def _plain_title(text: str) -> str:
    # MathML, <i>, a cut-off "<mml:math", and markup the record escaped
    # ("Low-&lt;formula formulatype="inline"&gt;&lt;tex …&gt;$\beta$")
    return re.sub(r"<[^>]*>?", " ", html.unescape(text or ""))


def title_similarity(a: str, b: str) -> float:
    ta, tb = _tokens(_plain_title(a)), _tokens(_plain_title(b))
    if not ta or not tb:
        return 0.0
    sequence = difflib.SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    overlap = len(set(ta) & set(tb)) / len(set(ta) | set(tb))
    return max(sequence, overlap)


_SMALL = {"a", "an", "the", "of", "in", "on", "for", "and", "to", "at", "by", "with", "from",
          "into", "its", "is", "as", "or", "via", "using", "based"}


def content_words(title: str) -> set[str]:
    """The title's words that say something ("bunch", "undulator"; not "of", "an"), a
    plural as its singular."""
    return {re.sub(r"(?<=[a-z]{3})s$", "", t) for t in _tokens(_plain_title(title))
            if t not in _SMALL}


def title_within(a: str, b: str) -> float:
    """How much of the shorter title the longer one has: 1.0 for "Modified lattice of a
    compact storage ring" in "Modified lattice of the compact storage ring in the cSTART
    project at …" (a title cut short is still that title)."""
    ca, cb = content_words(a), content_words(b)
    small, large = (ca, cb) if len(ca) <= len(cb) else (cb, ca)
    return len(small & large) / len(small) if small else 0.0


#: A written author that is a group, not a person ("ATLAS Collaboration").
_GROUP_WORDS = re.compile(r"\b(?:collaboration|group|team|consortium|committee|council|"
                          r"project|organi[sz]ation|association|society|cern|desy|ieee)\b", re.I)


def first_author_agrees(f: Fields, w: Work) -> bool | None:
    """The reference's first author is one of the record's people (however spelt: "Döbert"
    and "Doebert", "Tomás García" and "Tomás", a letter slipped, the given name written as
    the family name); None when the two cannot be compared."""
    from src.refcheck import people

    persons = [p for p in w.persons if people.readable(p[0])]
    if not f.surname or not persons or _GROUP_WORDS.search(f.surname) or \
            not people.readable(f.surname) or \
            max((len(k) for k in people.keys(f.surname)), default=0) < 2 or \
            f.surname.lower().strip(".") in ("al", "et", "and", "others"):
        return None             # nothing to compare, or a piece misread as a name ("t al")
    return people.is_among(f.surname, persons)


def fits_given(f: Fields, w: Work) -> tuple[str, str]:
    """Whether the author's own DOI is the work the reference describes: ("yes", ""),
    ("doubt", why) — perhaps not: a better DOI found by searching replaces it, and
    without one it stands — or ("no", why).

    The record decides by evidence, not by a loose likeness of titles: two papers by the
    same authors in the same journal share words ("… of an electron bunch moving in an
    arc of a circle" and "… of electrons in a bunch moving in an undulator"). So:

    * any of year (more than one apart), volume or first page differing: no;
    * the title the record's (85% alike): yes, unless the first author is not among the
      record's people and the title is short or only nearly the record's;
    * the title much like it (70%, or the shorter title within the longer): yes with
      the first author agreeing (or not comparable), no without;
    * a title less alike: yes only with the first page (and volume) agreeing as well
      as the first author; doubtful with the author agreeing alone; no otherwise.
    """
    # (a JACoW DOI names its edition; DataCite's year is when the proceedings came out,
    # HB'21's in 2024)
    if f.year and w.year and abs(f.year - w.year) > 1 and not w.doi.lower().startswith("10.18429/"):
        return "no", f"the record's year is {w.year}"
    if f.volume and w.volume and re.sub(r"\D", "", f.volume) != re.sub(r"\D", "", w.volume):
        return "no", f"the record's volume is {w.volume}"
    if f.page and w.page and not same_page(f.page, w):
        return "no", f"the record's first page is {re.split(r'[-–]', w.page)[0]}"
    numbers = bool(f.page and (w.page or w.article))      # (they agree: else returned)
    author = first_author_agrees(f, w)
    first = next((p[0] for p in w.persons), "")
    other = f"the record's first author is {first}" if first else "the authors differ"
    if not (f.title and w.title):
        return ("no", other) if author is False else ("yes", "")
    similar = title_similarity(f.title, w.title)
    within = title_within(f.title, w.title)
    named = f"the record's title is “{_plain_title(w.title).strip()[:90]}”"
    if similar >= 0.85:
        if author is False and (similar < 0.95 or len(content_words(f.title)) < 4):
            return "no", other
        return "yes", ""
    if author is False:
        return "no", f"{named} and its first author is {first}"
    if similar >= 0.7 or within >= 0.8:
        return "yes", ""
    if numbers and author:
        return "yes", ""
    if similar >= 0.5:
        return "doubt", named
    return "no", named


_PROCEEDINGS = re.compile(r"\b(?:proc|proceedings|conference|conf|workshop|symposium|meeting)\b",
                          re.I)


_SERIES = re.compile(r"\bConf(?:erence)?\.?\s*(?:Proc|Ser)|\bWeb\s+(?:of\s+)?Conf", re.I)


def _kind_conflict(f: Fields, w: Work) -> str:
    """Why the record is another kind of work than the reference ("" if it is not)."""
    # A journal article and a conference paper of the same title are two works.
    journalish = re.search(r"\b(?:Rev|J|Lett|Phys|Sci|Instrum|Instr|Nucl|Commun|Trans|Journal|"
                           r"Letters|Review)\b", f.container)
    journal_ref = f.kind in ("journal", "journal_accepted") or bool(
        f.container and not _PROCEEDINGS.search(f.container) and (f.volume or journalish))
    proceedings_ref = f.kind.startswith("conference") or bool(_PROCEEDINGS.search(f.container))
    record_proc = w.type in ("proceedings-article", "ConferencePaper") or \
        bool(_PROCEEDINGS.search(w.container))
    record_journal = w.type == "journal-article" and not _PROCEEDINGS.search(w.container)
    if _SERIES.search(f.container) or _SERIES.search(w.container):
        # proceedings published as a numbered series (AIP Conf. Proc., J. Phys.: Conf.
        # Ser.): a journal to Appendix B, a conference paper to some records
        journal_ref = proceedings_ref = False
    if journal_ref and record_proc:
        return f"the record is a conference paper ({w.container[:60]})"
    if proceedings_ref and record_journal:
        return f"the record is a journal article ({w.container[:60]})"
    books = ("book", "monograph", "edited-book", "reference-book", "Book", "")
    if f.kind == "book" and w.type not in books:
        return f"the record is a {w.type}"
    if f.kind == "book_chapter" and w.type not in books + ("book-chapter", "BookChapter"):
        return f"the record is a {w.type}"
    if proceedings_ref and w.type in ("report", "posted-content", "dataset", "Report",
                                                 "Preprint", "Dataset", "Software"):
        return f"the record is a {w.type}, not the conference paper"
    if f.publisher and w.publisher and \
            _fold(f.publisher).split()[0] not in _fold(w.publisher):
        return f"the record's publisher is {w.publisher}"
    return ""


def same_page(page: str, w: Work) -> bool:
    """*page* (as written) is the record's first page or its article number. An
    article-numbered paper's record may give its pages as "1-9" (IEEE): the
    article number written ("p. 4001309") is then no other paper's page."""
    mine = re.sub(r"\D", "", page)
    first = re.sub(r"\D", "", re.split(r"[-–]", w.page)[0]) if w.page else ""
    if mine and mine in (first, re.sub(r"\D", "", w.article)):
        return True
    return bool(re.fullmatch(r"1\s*[-–]\s*\d{1,3}", w.page or "")) and len(mine) >= 5


def _misspelled_author(f: Fields, w: Work) -> bool:
    """The first author's name one slip from the record's ("Nagatisev" for Nagaitsev),
    with the title the record's own."""
    if not (f.title and w.title and w.surnames and len(_tokens(f.title)) >= 4):
        return False
    if title_similarity(f.title, w.title) < 0.95:
        return False
    mine, theirs = _fold(f.surname), _fold(w.surnames[0])
    return len(mine) >= 4 and difflib.SequenceMatcher(None, mine, theirs).ratio() >= 0.8


def match(f: Fields, w: Work, *, strict: bool = True) -> tuple[bool, str]:
    """Whether *w* is the work *f* describes, and if not, why not.

    *strict* (taking a DOI the author did not give): the title must agree
    closely (or, with no title, volume, page, author and year all agree), and
    nothing the reference says may contradict the record. Otherwise (checking
    the author's own DOI) only a clear disagreement counts against it.
    """
    if strict and not (f.year or f.container or f.volume or f.jacow):
        return False, "the reference gives no year, journal or volume to check against"
    if strict and not f.title and not (w.volume and w.page):
        return False, "with no title, the record must show the volume and page"
    if f.title and w.title:
        similar = title_similarity(f.title, w.title)
        short = len(_tokens(f.title)) < 4
        need = (0.95 if short else 0.85) if strict else 0.5
        if similar < need:
            return False, f"the record's title is “{w.title[:90]}”"
    elif strict and not (f.volume and f.page and f.surname and f.year):
        return False, "the reference gives too little to be sure"
    if f.surname and w.surnames:
        from src.refcheck import people
        if not any(people.same(f.surname, s) for s in w.surnames if s) and \
                not _misspelled_author(f, w):
            if strict or not f.title:
                return False, f"the record's first author is {w.surnames[0]}"
    if f.year and w.year and abs(f.year - w.year) > 1 and not w.doi.lower().startswith("10.18429/"):
        return False, f"the record's year is {w.year}"   # (JACoW's: the year it came out)
    if f.volume and w.volume and re.sub(r"\D", "", f.volume) != re.sub(r"\D", "", w.volume):
        return False, f"the record's volume is {w.volume}"
    if f.page and w.page and not same_page(f.page, w):
        return False, f"the record's first page is {re.split(r'[-–]', w.page)[0]}"
    conflict = _kind_conflict(f, w)
    if strict and conflict:
        return False, conflict
    if strict:
        other = _another_paper(f, w)
        if other:
            return False, other
    return True, ""


def _jacow_doi_parts(doi: str) -> tuple[str, str, str] | None:
    m = re.fullmatch(r"10\.18429/JACoW-([A-Za-z\-]+?)[-_]?(\d{4})-([A-Za-z0-9]+)", doi or "", re.I)
    return (m.group(1), m.group(2), m.group(3).upper()) if m else None


def _same_paper_id(a: str, b: str) -> bool:
    """Whether paper IDs *a* and *b* are one, a slip of the pen allowed: a letter O for a
    zero ("MOPLO12" for "MOPL012"), a character dropped ("WET3AH2" for "WET3AH25"), or one
    character mistyped. (Title and authors agree already; two papers of one conference with
    one title and paper IDs one character apart are not met.)"""
    def norm(x: str) -> str:
        return x.upper().replace("O", "0").replace("I", "1")
    a, b = norm(a), norm(b)
    if a == b:
        return True
    if abs(len(a) - len(b)) == 1:
        short, long_ = sorted((a, b), key=len)
        return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= 1 and a[:2] == b[:2]


def _same_first_page(f: Fields, w: Work) -> bool:
    """The reference's first page is the record's ("SRF’22, …, pp. 746–750" for the SRF2021
    paper on pages 746-750): with title and authors agreeing, the conference written is a
    slip, not another paper."""
    mine = re.match(r"\d+", f.page or "")
    theirs = re.match(r"\d+", w.page or "")
    return bool(mine and theirs and int(mine.group(0)) == int(theirs.group(0)) and
                int(mine.group(0)) > 1)


def _held(series: str, year: str, record: tuple[str, str, str]) -> bool:
    """Whether JACoW held the conference the reference names (IPAC’07, PAC2018 and
    ICALEPCS’16 never were: a slip, which rejects no record). True when the JACoW
    conference list cannot tell (it does not know the record's own conference either)."""
    try:
        from src.annexb.conferences import label_in, venue
        written, own = label_in(f"{series}{year}"), label_in(f"{record[0]}{record[1]}")
        if not written or not own or not venue(own[0]):
            return True
        return bool(venue(written[0]))
    except Exception:  # noqa: BLE001 — no list: the reference is taken at its word
        log.debug("ignored", exc_info=True)
        return True


def _another_paper(f: Fields, w: Work) -> str:
    """Why *w* is another paper than the one *f* names, though title and author agree
    ("" if it is not): a JACoW paper of another conference or with another paper ID (the
    same title at IPAC'23 and IPAC'24), or a record whose title lacks a name the
    reference's title gives ("EuPRAXIA Conceptual Design Report" for
    "EuPRAXIA@SPARC_LAB Conceptual Design Report")."""
    # (the conference and paper ID the reference writes, not those of the author's DOI,
    # which may be the wrong one)
    parts = _jacow_doi_parts(w.doi)
    named = f.conference
    if parts and named and not _same_first_page(f, w):
        series = re.sub(r"[^a-z]", "", parts[0].lower())
        if (parts[1] != named[1] or series != re.sub(r"[^a-z]", "", named[0].lower())) and \
                _held(named[0], named[1], parts):
            return f"the record is a paper of {parts[0]}{parts[1]}, not of {named[0]} {named[1]}"
    if parts and f.paper and not any(_same_paper_id(parts[2], p) for p in f.papers or (f.paper,)):
        return f"the record is paper {parts[2]}, not {f.paper}"
    if f.title and w.title:
        mine, theirs = set(_tokens(_plain_title(f.title))), set(_tokens(_plain_title(w.title)))
        if theirs and theirs < mine:
            names = [word for word in re.findall(r"[A-Za-z][A-Za-z0-9]*", f.title)
                     if word.lower() in mine - theirs and
                     (len(word) > 1 and word.isupper() or re.search(r"[a-z][A-Z]", word))]
            if names:
                return f"the record's title “{w.title[:90]}” has no {names[0]}"
    return ""


# ---------------------------------------------------------------------------
# Asking, with a cache
# ---------------------------------------------------------------------------

class _Cache:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.data: dict | None = None
        self.path: Path | None = None

    def _load(self) -> dict:
        if self.data is None:
            try:
                from src.references import cache_dir
                self.path = cache_dir() / "doi_lookups.json"
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                log.debug("ignored", exc_info=True)
                self.data = {}
        assert self.data is not None
        return self.data

    def get(self, url: str):
        with self.lock:
            entry = self._load().get(url)
        if not entry:
            return None
        days = _CACHE_DAYS if entry.get("found") else _MISS_DAYS
        return entry if time.time() - entry.get("t", 0) < days * 86400 else None

    def put(self, url: str, status: int, body) -> None:
        with self.lock:
            data = self._load()
            data[url] = {"t": time.time(), "status": status, "body": body,
                         "found": status == 200}
            if self.path:
                try:
                    tmp = self.path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(data), encoding="utf-8")
                    tmp.replace(self.path)
                except OSError:
                    pass


CACHE = _Cache()
UNREACHABLE = object()

#: Seconds between two requests to one service: Crossref's public pool answers
#: "429 Too Many Requests" to a faster client, and a DOI not found because
#: Crossref did not answer is a DOI missed.
_PACE = {"crossref": 0.2, "datacite": 0.1}
_RETRIES = 2
_turns: dict[str, float] = {}
_turns_lock = threading.Lock()


def _wait_turn(service: str) -> None:
    gap = _PACE.get(service, 0.0)
    if not gap:
        return
    with _turns_lock:
        now = time.monotonic()
        start = max(now, _turns.get(service, 0.0) + gap)
        _turns[service] = start
    if start > now:
        time.sleep(start - now)


def _retry_after(resp, attempt: int) -> float:
    """How long to wait before asking again: the service's Retry-After, at most 10 s."""
    try:
        wait = float(resp.headers.get("Retry-After", ""))
    except (TypeError, ValueError):
        wait = 1.5 * (attempt + 1)
    return max(0.5, min(wait, 10.0))


def _get(url: str, params: dict | None = None, service: str = "crossref") -> Any:
    """(status, JSON body) or UNREACHABLE. Cached by URL and parameters."""
    import httpx

    from src.lookup_status import STATUS

    key = url + ("?" + json.dumps(params, sort_keys=True) if params else "")
    hit = CACHE.get(key)
    if hit:
        return hit["status"], hit["body"]
    agent = "jacow-prescreen"
    email = os.getenv("CROSSREF_EMAIL", "").strip()
    if email and "crossref" in url:
        agent += f" (mailto:{email})"
    resp = None
    with STATUS.attempt(service) as outcome:
        for attempt in range(_RETRIES + 1):
            _wait_turn(service)
            try:
                resp = httpx.get(url, params=params, timeout=_TIMEOUT, follow_redirects=True,
                                 headers={"User-Agent": agent, "Accept": "application/json"})
            except Exception as exc:  # noqa: BLE001 — no answer is not a "no"
                outcome.failed(f"{type(exc).__name__}: {exc}")
                return UNREACHABLE
            if resp.status_code in (429, 503) and attempt < _RETRIES:
                # Too many requests (Crossref's public pool): wait as asked, then again.
                time.sleep(_retry_after(resp, attempt))
                continue
            break
        if resp is None:
            return UNREACHABLE
        if resp.status_code not in (200, 404):
            outcome.failed(f"HTTP {resp.status_code}")
            return UNREACHABLE
        outcome.succeeded()
    try:
        body = resp.json() if resp.status_code == 200 else None
    except ValueError:
        body = None
    CACHE.put(key, resp.status_code, body)
    return resp.status_code, body


def lookup(doi: str):
    """The record of *doi* (a :class:`Work`), None if no registry knows it, or UNREACHABLE."""
    doi = clean(doi)
    if not DOI_RE.fullmatch(doi):
        return None
    reached = False
    if not doi.lower().startswith(("10.18429/", "10.48550/")):
        answer = _get(f"https://api.crossref.org/works/{doi}")
        if answer is not UNREACHABLE:
            reached = True
            status, body = answer
            if status == 200 and body:
                return _work_from_crossref(body.get("message") or {})
    answer = _get(f"https://api.datacite.org/dois/{doi}", service="datacite")
    if answer is not UNREACHABLE:
        reached = True
        status, body = answer
        if status == 200 and body and body.get("data"):
            return _work_from_datacite(body["data"])
    # Neither knows it: does it exist at all (another registry)?
    answer = _get(f"https://doi.org/api/handles/{doi}", service="doi.org")
    if answer is UNREACHABLE:
        return UNREACHABLE if not reached else None
    status, body = answer
    if status == 200 and body and body.get("responseCode") == 1:
        return Work(doi=doi, source="doi.org")       # exists; nothing to compare with
    return None


def _search_crossref(f: Fields, *, simple: bool = False) -> list[Work]:
    query = " ".join(x for x in ((f.title, f.surname) if simple else
                                 (f.title, f.container, f.surname, str(f.year or ""),
                                  f.volume, f.page)) if x)
    if not query.strip():
        return []
    params = {"query.bibliographic": query[:400], "rows": "6",
              "select": "DOI,title,author,issued,container-title,volume,page,type,"
                        "article-number,publisher"}
    if f.surname:
        params["query.author"] = f.surname
    answer = _get("https://api.crossref.org/works", params=params)
    if answer is UNREACHABLE or answer[0] != 200 or not answer[1]:
        return []
    return [_work_from_crossref(item) for item in
            (answer[1].get("message") or {}).get("items") or []]


_SELECT = "DOI,title,author,issued,container-title,volume,page,type,article-number,publisher"


def _search_crossref_title(f: Fields) -> list[Work]:
    """Crossref by the title alone, around the reference's year: finds a paper a
    bibliographic query buries ("Operation of a free-electron laser from the
    extreme ultraviolet to the water window", Nat. Photonics, 156 authors)."""
    if len(_tokens(f.title)) < 3:
        return []
    params = {"query.title": f.title[:300], "rows": "6", "select": _SELECT}
    if f.year:
        params["filter"] = f"from-pub-date:{f.year - 2},until-pub-date:{f.year + 1}"
    answer = _get("https://api.crossref.org/works", params=params)
    if answer is UNREACHABLE or answer[0] != 200 or not answer[1]:
        return []
    return [_work_from_crossref(item) for item in
            (answer[1].get("message") or {}).get("items") or []]


def _jacow_words(title: str) -> list[str]:
    """The title's words for DataCite: a possessive as a prefix ("Fermilab's" →
    fermilab*), since DataCite keeps "fermilab's" as one word."""
    words = []
    for m in re.finditer(r"[a-z0-9]+(['’][a-z]+)?", _fold(title)):
        word = m.group(0)
        if m.group(1):
            word = word[:-len(m.group(1))] + "*"
        if len(word.rstrip("*")) > 2:
            words.append(word)
    return words[:12]


def _quoted_name(name: str) -> str:
    name = re.sub(r'["\\]', "", name).strip()
    return f'"{name}"' if re.search(r"[\s\-]", name) else name


def _search_jacow(f: Fields, *, loose: bool = False) -> list[Work]:
    """JACoW papers (DOI prefix 10.18429, registered with DataCite) by title: every
    word of it, or (*loose*) any word of it with the first author's name, for a
    title written with a word changed ("Deterministic lattice approach" for
    "Deterministic Approach to the Lattice Design")."""
    words = _jacow_words(f.title)
    if len(words) < 3 or (loose and not f.surname):
        return []
    query = "prefix:10.18429 AND titles.title:(" + (" OR " if loose else " AND ").join(words) + ")"
    if loose:
        query += " AND creators.familyName:" + _quoted_name(f.surname)
    answer = _get("https://api.datacite.org/dois",
                  params={"query": query, "page[size]": "10" if loose else "5"},
                  service="datacite")
    if answer is UNREACHABLE or answer[0] != 200 or not answer[1]:
        return []
    return [_work_from_datacite(d) for d in answer[1].get("data") or []]


#: A record that is not the paper itself: its withdrawal, retraction or erratum.
_NOT_THE_PAPER = re.compile(r"^\s*(?:WITHDRAWN|RETRACTED|Retraction|Erratum|Errata|Corrigendum|"
                            r"Publisher['’]?s?\s+Note|Expression\s+of\s+Concern)\b", re.I)


def _evidence(f: Fields, w: Work) -> int:
    """How much the reference says agrees with the record beyond its title."""
    score = 0
    if f.volume and w.volume and re.sub(r"\D", "", f.volume) == re.sub(r"\D", "", w.volume):
        score += 1
    if f.page and w.page and same_page(f.page, w):
        score += 1
    kinds = {"journal": ("journal-article", "JournalArticle"),
             "conference": ("proceedings-article", "ConferencePaper")}
    if w.type in kinds.get(f.kind.split("_")[0] if f.kind.startswith("conference") else f.kind, ()):
        score += 1
    if w.doi.lower().startswith("10.18429/") and _at_jacow_conference(f):
        score += 2             # JACoW's own DOI, not a lab's copy of the paper (OSTI's 10.2172)
    if f.surname and w.surnames:
        from src.refcheck import people
        if people.keys(f.surname) & people.keys(w.surnames[0]):
            score += 1         # of two records of one paper, the one whose authors are names
    if w.type in ("posted-content", "Preprint") and not f.arxiv:
        score -= 1             # the published paper, not its preprint (Research Square's)
    return score


def _at_jacow_conference(f: Fields) -> bool:
    from src.annexb.conferences import label_in

    return bool(f.jacow or (f.container and label_in(f.container)))


def _pick(f: Fields, passing: dict[str, Work]) -> Work | None:
    """The one record of those that fit. A withdrawal or an erratum is not the paper;
    of the rest, the one that agrees with more of what the reference says (the
    journal article over its preprint report or its reprint as a book chapter),
    else the one whose title is clearly closer; a near tie is the editor's."""
    works = [w for w in passing.values() if not _NOT_THE_PAPER.match(_plain_title(w.title))] \
        if not _NOT_THE_PAPER.match(f.title) else list(passing.values())
    if not works:
        return None
    if len(works) == 1:
        return works[0]
    ranked = sorted(works, key=lambda w: (_evidence(f, w), title_similarity(f.title, w.title)),
                    reverse=True)
    a, b = ranked[0], ranked[1]
    if _evidence(f, a) > _evidence(f, b):
        return a
    if title_similarity(f.title, a.title) - title_similarity(f.title, b.title) > 0.1:
        return a
    return None


def _passing(f: Fields, candidates: list[Work]) -> dict[str, Work]:
    passing: dict[str, Work] = {}
    for work in candidates:
        if work.doi and match(f, work)[0]:
            passing.setdefault(work.doi.lower(), work)
    return passing


def _jacow_kind(f: Fields) -> bool:
    return bool(f.kind.startswith("conference") or f.jacow or re.search(r"\bProc\b", f.container))


def _same_journal(written: str, record: str) -> bool:
    """The journal written ("Nucl. Instr. Meth. A") is the record's ("Nuclear Instruments
    and Methods in Physics Research Section A: Accelerators, …")."""
    from src.annexb.journals import abbreviate

    def key(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", abbreviate(name)[0].lower())

    a, b = key(written), key(record)
    return bool(a and b) and (a == b or (len(a) >= 8 and b.startswith(a)))


def _by_coordinates(f: Fields) -> list[Work]:
    """With no title, a journal article is its journal, volume and first page ("J. Alpha
    et al., Phys. Rev. Accel. Beams 20, 054402 (2017)"): the records of the first author
    in that journal, of which the one at that volume and page is the paper. The journal
    is asked for by its full name, the only one a registry's search knows."""
    if f.title or not (f.surname and f.container and f.volume and f.page):
        return []
    from src.annexb.journals import full_names

    for name in full_names(f.container)[:2]:
        params = {"query.author": f.surname, "query.container-title": name[:200],
                  "rows": "40", "select": _SELECT}
        if f.year:
            params["filter"] = f"from-pub-date:{f.year - 1},until-pub-date:{f.year + 1}"
        answer = _get("https://api.crossref.org/works", params=params)
        if answer is UNREACHABLE or answer[0] != 200 or not answer[1]:
            continue
        found = _at_coordinates(f, [_work_from_crossref(item) for item in
                                    (answer[1].get("message") or {}).get("items") or []])
        if found:
            return found
    return []


def _at_coordinates(f: Fields, works: list[Work]) -> list[Work]:
    """Those of *works* in the reference's journal, at its volume and first page, by
    its first author (and of its year, when it gives one)."""
    from src.refcheck import people

    if f.title or not (f.surname and f.container and f.volume and f.page):
        return []
    return [w for w in works if w.doi and w.surnames
            and people.same(f.surname, w.surnames[0])
            and re.sub(r"\D", "", w.volume) == re.sub(r"\D", "", f.volume)
            and w.page and same_page(f.page, w) and not _NOT_THE_PAPER.match(w.title)
            and not (f.year and w.year and abs(f.year - w.year) > 1)
            and _same_journal(f.container, w.container)]


def find(f: Fields) -> Work | None:
    """The one DOI a registry gives for *f*, checked against everything it says."""
    if f.jacow:
        series, year, paper = f.jacow
        work = lookup(f"10.18429/JACoW-{series}{year}-{paper}")
        if isinstance(work, Work):
            if not work.title:
                return work              # it exists: the conference and paper ID name it
            if match(f, work)[0]:
                return work
    candidates: list[Work] = []
    if f.title or (f.volume and f.page):
        candidates += _search_crossref(f)
    if f.title and _jacow_kind(f):
        candidates += _search_jacow(f)
    passing = _passing(f, candidates)
    if not passing and not f.title:
        # the journal, the volume, the first page and the first author all the record's:
        # one such record is the paper, whether or not the reference gives its year
        there = {w.doi.lower(): w for w in _at_coordinates(f, candidates) or _by_coordinates(f)}
        if len(there) == 1:
            return next(iter(there.values()))
    if not passing and f.title:
        # Not among the first answers: the title alone, then (JACoW) any of its words
        # with the first author
        more = _search_crossref_title(f)
        if _jacow_kind(f):
            more += _search_jacow(f, loose=True)
        passing = _passing(f, more)
    return _pick(f, passing)


# ---------------------------------------------------------------------------
# A DOI one slip from the right one
# ---------------------------------------------------------------------------

#: The registrant a DOI's suffix gives away, when the prefix itself is mistyped.
_PREFIX_OF = ((re.compile(r"(?:PhysRev|RevModPhys)", re.I), "10.1103"),
              (re.compile(r"j\.[a-z]+\.\d{4}\.", re.I), "10.1016"),     # j.nima.2019.162345
              (re.compile(r"JACoW-", re.I), "10.18429"),
              (re.compile(r"arXiv\.", re.I), "10.48550"),
              (re.compile(r"1748-0221/", re.I), "10.1088"))             # JINST
_PROBES = 24


def _one_slip(a: str, b: str) -> bool:
    """*a* and *b* differ by one character: changed, added, dropped, or two swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and
                                  a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = sorted((a, b), key=len)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def near_spellings(doi: str, f: Fields) -> list[str]:
    """DOIs one slip from *doi*, likeliest first: those the reference's own
    volume, page and year suggest, a mistyped prefix, then a dot left out
    (``PhysRevSTAB.2114202``), a dot doubled, a letter O for a zero."""
    prefix, _, suffix = doi.partition("/")
    out: list[str] = []
    seen = {doi.lower()}

    def add(p: str, s: str) -> None:
        candidate = f"{p}/{s}"
        if candidate.lower() not in seen and DOI_RE.fullmatch(candidate):
            seen.add(candidate.lower())
            out.append(candidate)

    if f.volume and f.page:
        # Volume and page run together: "PhysRevSTAB.2114202" for vol. 2, p. 114202.
        joined = re.escape(f.volume + f.page)
        for m in re.finditer(rf"(?<![0-9]){joined}(?![0-9])", suffix):
            add(prefix, suffix[:m.start()] + f"{f.volume}.{f.page}" + suffix[m.end():])
        m = re.match(r"(PhysRev[A-Za-z]*|RevModPhys)(?=[.\d]|$)", suffix)
        if m:                                              # APS: Journal.volume.page
            add(prefix, f"{m.group(1)}.{f.volume}.{f.page}")
    for m in re.finditer(r"\d+", suffix):                  # a digit wrong, added or dropped
        for value in (f.volume, f.page, str(f.year or "")):
            digits = re.sub(r"\D", "", value)
            if len(digits) >= 3 and _one_slip(m.group(0), digits):
                add(prefix, suffix[:m.start()] + digits + suffix[m.end():])
    for pattern, registrant in _PREFIX_OF:
        if pattern.match(suffix) and prefix != registrant:
            add(registrant, suffix)
    for i in range(1, len(suffix)):                        # a dot left out
        a, b = suffix[i - 1], suffix[i]
        if b.isdigit() and (a.isdigit() or a.isalpha()) or (a.isdigit() and b.isalpha()):
            add(prefix, suffix[:i] + "." + suffix[i:])
    add(prefix, re.sub(r"\.{2,}", ".", suffix))
    add(prefix, re.sub(r"(?<=[\d.])[Oo](?=\d)|(?<=\d)[Oo](?=[.\d]|$)", "0", suffix))
    add(prefix, re.sub(r"(?<=\d)[lI](?=[.\d]|$)|(?<=[.])[lI](?=\d)", "1", suffix))
    return out[:_PROBES]


def _exists(doi: str) -> bool | None:
    """Whether doi.org knows *doi* (every registry's DOIs), or None with no answer."""
    answer = _get(f"https://doi.org/api/handles/{doi}", service="doi.org")
    if answer is UNREACHABLE:
        return None
    status, body = answer
    return bool(status == 200 and body and body.get("responseCode") == 1)


def _agreement(f: Fields, w: Work) -> tuple[int, bool]:
    """(how much the record agrees with the reference, enough to be sure); -1 if it disagrees."""
    if not w.title and not w.surnames:
        return 0, False
    if not match(f, w, strict=False)[0]:
        return -1, False
    title = bool(f.title and w.title and title_similarity(f.title, w.title) >= 0.85)
    surname = bool(f.surname and any(_fold(f.surname) == _fold(s) or _fold(f.surname) in
                                     _fold(s).split() for s in w.surnames if s))
    year = bool(f.year and w.year and f.year == w.year)
    volume = bool(f.volume and w.volume and
                  re.sub(r"\D", "", f.volume) == re.sub(r"\D", "", w.volume))
    page = bool(f.page and w.page and re.sub(r"\D", "", f.page) ==
                re.sub(r"\D", "", re.split(r"[-–]", w.page)[0]))
    points = 2 * title + surname + year + volume + page
    return points, title or (volume and page) or (surname and year and (volume or page))


def respell(f: Fields, doi: str) -> tuple[Work | None, list[Work], bool]:
    """The DOI one slip from *doi* that exists and fits the reference.

    (record, other near spellings that exist, sure): sure when its record
    agrees with the reference (the title, or the volume and page, or the
    first author, year and volume or page) and no other near spelling fits
    as well. With nothing in the reference to check against, the only near
    spelling that exists is offered, never sure.
    """
    from concurrent.futures import ThreadPoolExecutor

    candidates = near_spellings(doi, f)
    if not candidates:
        return None, [], False
    with ThreadPoolExecutor(max_workers=8) as pool:
        known = list(pool.map(_exists, candidates))
    works: list[Work] = []
    for candidate, exists in zip(candidates, known):
        if exists:
            work = lookup(candidate)
            works.append(work if isinstance(work, Work) else Work(doi=candidate, source="doi.org"))
    if not works:
        return None, [], False
    scored = sorted(((*_agreement(f, w), w) for w in works), key=lambda s: s[0], reverse=True)
    fitting = [s for s in scored if s[0] >= 0]
    if not fitting:
        return None, [], False
    points, sure, best = fitting[0]
    others = [s[2] for s in fitting[1:]]
    if sure and not any(s[0] >= points for s in fitting[1:]):
        return best, others, True
    if len(fitting) == 1 or points > fitting[1][0]:
        return best, others, False
    return None, [], False


def _slip(written: str, right: str) -> str:
    """What the slip was, in a few words."""
    wp, _, ws = written.lower().partition("/")
    rp, _, rs = right.lower().partition("/")
    if wp != rp:
        return f"the prefix is {rp}, not {wp}"
    if rs.replace(".", "") == ws.replace(".", ""):
        return "a dot left out" if len(rs) > len(ws) else "a dot too many"
    if len(rs) > len(ws):
        return "a character left out"
    if len(rs) < len(ws):
        return "a character too many"
    diff = [i for i in range(len(rs)) if rs[i] != ws[i]]
    if len(diff) == 2:
        return "two characters swapped"
    if not diff:
        return "its spelling"
    as_written = written.partition("/")[2][diff[0]]
    return f"'{as_written}' for '{right.partition('/')[2][diff[0]]}'"


def _respelled(f: Fields, given: str, doi: str, problem: str, *, sure_only: bool = False
               ) -> DoiReport | None:
    best, others, sure = respell(f, doi)
    if best is None or (sure_only and not sure):
        return None
    shown = display(best.doi, doi)
    slip = _slip(doi, best.doi)
    source = best.source or "doi.org"
    if sure:
        record = f"its {source} record" if best.title else "it"
        return DoiReport("corrected", given, shown, source,
                         f"{problem}, a typo ({slip}): {shown} exists and {record} agrees with "
                         "this reference")
    reason = f"{problem}; possibly {shown} ({slip}), which exists"
    reason += f": {_describe(best)}" if best.title else ", but the reference gives nothing " \
        "to check it against"
    if others:
        reason += ". Other near spellings that exist: " + ", ".join(display(o.doi) for o in others)
    return DoiReport("possible", given, shown, source, reason,
                     [display(o.doi) for o in others])


def display(right: str, written: str = "") -> str:
    """*right* as it should be written: JACoW's own form, else the author's capitals.

    DOIs ignore case, and registries often answer in lower case
    (``jacow-ipac2025-tupm114``, ``physrevstab.2.114202``). Written in the
    author's capitals where the two agree, a correction changes only what was
    wrong, and "PhysRevSTAB" stays as the author and APS write it.
    """
    m = re.fullmatch(r"10\.18429/jacow-([a-z]+)(\d{4})-([a-z0-9]+)", right, re.I)
    if m:
        from src.annexb.conferences import jacow_series   # eeFACT2016: JACoW's capitals
        mine = re.fullmatch(r"10\.18429/jacow-([a-z]+)\d{4}-[a-z0-9]+", written, re.I)
        series = jacow_series(m.group(1), m.group(2), mine.group(1) if mine else "")
        return f"10.18429/JACoW-{series}{m.group(2)}-{m.group(3).upper()}"
    if not written:
        return right
    out = []
    matcher = difflib.SequenceMatcher(None, written.lower(), right.lower(), autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        out.append(written[i1:i2] if tag == "equal" else right[j1:j2])
    return "".join(out)


def loose_match(f: Fields, w: Work) -> tuple[bool, float, list[str]]:
    """A record close enough to show the editor: (shown?, rank, what differs).

    Looser than :func:`match`: a title 60% alike, a year two off, a type or a
    publisher that disagrees are allowed, but each is named, so the editor
    sees exactly why it is only a possible DOI. Titles must be 75% alike, and
    at most one thing may disagree.
    """
    notes: list[str] = []
    similar = title_similarity(f.title, w.title) if (f.title and w.title) else 0.0
    if f.title and w.title:
        if similar < 0.75:
            return False, 0.0, []
        if similar < 0.95:
            notes.append(f"the title is {similar:.0%} alike")
    elif not (f.volume and f.page and w.volume and w.page):
        return False, 0.0, []
    elif re.sub(r"\D", "", f.volume) != re.sub(r"\D", "", w.volume) or \
            re.sub(r"\D", "", f.page) != re.sub(r"\D", "", re.split(r"[-–]", w.page)[0]):
        return False, 0.0, []        # with no title, the volume and page are the reference
    rank = similar
    if f.surname and w.surnames:
        mine = _fold(f.surname)
        if any(mine == _fold(s) or mine in _fold(s).split() for s in w.surnames if s):
            rank += 0.2
        elif similar >= 0.9:
            notes.append(f"the first author is {w.surnames[0]}")
        else:
            return False, 0.0, []
    if f.year and w.year:
        if abs(f.year - w.year) > 2:
            return False, 0.0, []
        if f.year != w.year:
            notes.append(f"the year is {w.year}, not {f.year}")
        else:
            rank += 0.1
    if f.volume and w.volume and re.sub(r"\D", "", f.volume) != re.sub(r"\D", "", w.volume):
        if similar < 0.9:
            return False, 0.0, []
        notes.append(f"the volume is {w.volume}, not {f.volume}")
    if f.page and w.page:
        first = re.split(r"[-\u2013]", w.page)[0]
        if re.sub(r"\D", "", f.page) != re.sub(r"\D", "", first):
            notes.append(f"the first page is {first}, not {f.page}")
            rank -= 0.1
        else:
            rank += 0.1
    conflict = _kind_conflict(f, w)
    if conflict and not conflict.startswith("the record's publisher"):
        notes.append(conflict.replace("the record is", "it is", 1))    # journal vs conference
        rank -= 0.2
    if f.publisher and w.publisher and _fold(f.publisher).split()[0] not in _fold(w.publisher):
        notes.append(f"the publisher is {w.publisher}")
        rank -= 0.1
    if w.type in ("posted-content", "Preprint"):
        rank -= 0.05                     # the published version first, when both fit
    # One thing may disagree (a year, a page, the kind of work); two, and it is
    # most likely another work with a similar title.
    disagreements = sum(1 for n in notes if not n.startswith("the title is"))
    if disagreements > 1:
        return False, 0.0, []
    return True, rank, notes


def _first_author_is(f: Fields, w: Work) -> bool:
    return bool(w.surnames) and _fold(w.surnames[0]) == _fold(f.surname)


def _by_author(f: Fields) -> list[Work]:
    """With no title: the papers whose first author is the reference's, at its JACoW
    conference ("V. Alpha et al., in Proc. IPAC’16, …") or in its journal's volume
    and year ("J. Alpha, Phys. Rev. Accel. Beams, vol. 5, 2002")."""
    if f.title or not f.surname:
        return []
    from src.annexb.conferences import label_in

    found = label_in(f.container) if f.container else None
    conference = found[0].doi_id if found else (f"{f.jacow[0]}{f.jacow[1]}" if f.jacow else "")
    if conference:
        query = (f"doi:10.18429/JACoW-{conference}-* AND creators.familyName:"
                 + _quoted_name(f.surname))
        answer = _get("https://api.datacite.org/dois",
                      params={"query": query, "page[size]": "25"}, service="datacite")
        if answer is UNREACHABLE or answer[0] != 200 or not answer[1]:
            return []
        works = [_work_from_datacite(d) for d in answer[1].get("data") or []]
        return [w for w in works if _first_author_is(f, w)]
    if not (f.container and f.volume and f.year) or f.page:
        return []
    params = {"query.author": f.surname, "query.container-title": f.container, "rows": "20",
              "select": _SELECT, "filter": f"from-pub-date:{f.year},until-pub-date:{f.year}"}
    answer = _get("https://api.crossref.org/works", params=params)
    if answer is UNREACHABLE or answer[0] != 200 or not answer[1]:
        return []
    works = [_work_from_crossref(item) for item in
             (answer[1].get("message") or {}).get("items") or []]
    return [w for w in works if _first_author_is(f, w) and
            re.sub(r"\D", "", w.volume) == re.sub(r"\D", "", f.volume)]


def find_possible(f: Fields, exclude: set[str] | None = None
                  ) -> tuple[Work | None, list[str], list[str]]:
    """The closest record a looser search gives: (record, what differs, other DOIs)."""
    exclude = {d.lower() for d in exclude or set()}
    if not f.title:
        alone = [w for w in _by_author(f) if w.doi and w.doi.lower() not in exclude]
        if len(alone) > 1 and f.jacow:
            # "paper MOPA123" for MOPA132: the one of them a slip from the ID written
            alone = [w for w in alone if _one_slip(w.doi.rsplit("-", 1)[-1].upper(),
                                                  f.jacow[2].upper())]
            if len(alone) == 1:
                return alone[0], [f"the reference gives no title, and its paper ID "
                                  f"{f.jacow[2]} is one slip from this paper's"], []
        if len(alone) == 1:
            # the one paper of that first author there: the editor checks its title
            return alone[0], ["the reference gives no title: the only paper there whose first "
                              f"author is {f.surname}"], []
    candidates: list[Work] = []
    if f.title or (f.volume and f.page):
        candidates += _search_crossref(f)
        if f.title:
            candidates += _search_crossref(f, simple=True)
    if f.title and (f.kind.startswith("conference") or f.jacow or
                    re.search(r"\bProc\b", f.container)):
        candidates += _search_jacow(f)
    ranked: dict[str, tuple[float, Work, list[str]]] = {}
    for work in candidates:
        if not work.doi or work.doi.lower() in exclude:
            continue
        ok, rank, notes = loose_match(f, work)
        if ok and (work.doi.lower() not in ranked or ranked[work.doi.lower()][0] < rank):
            ranked[work.doi.lower()] = (rank, work, notes)
    if not ranked:
        return None, [], []
    order = sorted(ranked.values(), key=lambda r: r[0], reverse=True)
    best = order[0]
    others = [display(r[1].doi) for r in order[1:3]]
    return best[1], best[2], others


def _describe(w: Work) -> str:
    where = ", ".join(x for x in (w.container[:60], str(w.year or "")) if x)
    return f"“{_plain_title(w.title)[:90].strip()}”" + (f" ({where})" if where else "")


# ---------------------------------------------------------------------------
# The verdict on one reference
# ---------------------------------------------------------------------------

@dataclass
class DoiReport:
    status: str            # ok | found | corrected | possible | wrong | unresolved | unknown | none
    written: str = ""      # the DOI as the author wrote it
    doi: str = ""          # the DOI to give (found, corrected or possible)
    source: str = ""
    reason: str = ""
    others: list[str] = field(default_factory=list)   # other close records (possible)


_NO_DOI = re.compile(r"\bpresented at\b|\bthis conference\b|\bunpublished\b|\bsubmitted\b|"
                     r"\bprivate communication\b|\bin preparation\b|\bto be published\b", re.I)


def check(text: str, kind: str = "") -> DoiReport:
    """Is the reference's DOI right, and if it has none, is there one?"""
    f = fields_of(text, kind)
    written = written_dois(text)
    if written:
        given = written[-1][2]
        doi = clean(given.replace("10,", "10.", 1))
        work = lookup(doi)
        if work is UNREACHABLE:
            return DoiReport("unknown", given)
        if isinstance(work, Work):
            verdict, why = fits_given(f, work) if work.title else ("yes", "")
            if verdict != "yes" and work.title and \
                    set(_tokens(_plain_title(work.title))) <= set(_tokens(text)):
                verdict = "yes"          # "…, Chapter 11- FFAG, Linear": the record is named
            if verdict == "yes":
                return DoiReport("ok", given, doi if doi != given else "", work.source)
            right = find(f)
            if right and right.doi.lower() != doi.lower():
                shown = display(right.doi, doi)
                return DoiReport("corrected", given, shown, right.source,
                                 f"the cited DOI is another paper's ({why}); {right.source} "
                                 f"gives {shown} for this reference")
            if verdict == "doubt":
                # nothing better found: the author's DOI stands (what differs is shown as a
                # suggestion beside the reference)
                return DoiReport("ok", given, doi if doi != given else "", work.source)
            # A digit wrong can make another paper's DOI: one slip away may be this one's.
            problem = f"the cited DOI {doi} is another paper's ({why})"
            return _respelled(f, given, doi, problem, sure_only=True) or \
                _possible(f, given, doi, f"the cited DOI is another paper's ({why})") or \
                DoiReport("wrong", given, source=work.source,
                          reason=f"the cited DOI is another paper's: {why}")
        right = find(f)
        if right:
            near = difflib.SequenceMatcher(None, doi.lower(), right.doi.lower()).ratio() > 0.8
            shown = display(right.doi, doi)
            return DoiReport("corrected", given, shown, right.source,
                             f"the cited DOI {doi} does not exist"
                             + (f", a typo ({_slip(doi, right.doi)})" if near else "")
                             + f"; {right.source} gives {shown} for this reference")
        problem = f"the cited DOI {doi} does not exist"
        return _respelled(f, given, doi, problem) or _possible(f, given, doi, problem) or \
            DoiReport("unresolved", given,
                      reason=f"the cited DOI {doi} does not exist (no registry knows it, and "
                             "no near spelling of it fits)")
    if _NO_DOI.search(text) or f.arxiv or kind in ("web", "private_comm", "unpublished"):
        return DoiReport("none")
    right = find(f)
    if right:
        shown = display(right.doi)
        return DoiReport("found", doi=shown, source=right.source,
                         reason=f"{right.source} gives {shown} for this reference")
    return _possible(f, "", "", "") or DoiReport("none")


def _possible(f: Fields, given: str, doi: str, problem: str) -> DoiReport | None:
    """A looser search's closest record, offered for the editor to check."""
    work, notes, others = find_possible(f, exclude={doi} if doi else None)
    if work is None:
        return None
    shown = display(work.doi, doi)
    reason = (f"{problem}; " if problem else "") + \
        f"possibly {shown}: {work.source}'s closest record is {_describe(work)}"
    if notes:
        reason += " — " + "; ".join(notes)
    if others:
        reason += ". Other close records: " + ", ".join(others)
    return DoiReport("possible", given, shown, work.source, reason, others)
