"""References written in another citation style, put in the order the reader knows.

Reference managers and Google Scholar's "Cite" box write a journal article in a handful
of fixed layouts, none of them Appendix B's:

* APA        ``Alpha, A., & Beta, B. (2003). Title of the paper. Journal Name, 21(4), 1436–1441.``
* Harvard    ``Alpha, A. and Beta, B., 2003. Title of the paper. Journal name, 21(4), pp.1436-1441.``
* MLA        ``Alpha, Andrew, et al. "Title of the paper." Journal Name 21.4 (2003): 1436-1441.``
* Chicago    ``Alpha, Andrew, and Bob Beta. "Title." Journal Name 21, no. 4 (2003): 1436-1441.``
* Vancouver  ``Alpha A, Beta B. Title of the paper. Journal Name. 2003;21(4):1436-41.``
* GB/T 7714  ``Alpha A, Beta B. Title of the paper[J]. Journal Name, 2003, 21(4): 1436-1441.``
* AIP        ``A. Alpha, B. Beta; Title of the paper. Journal Name 1 July 2003; 21 (4): 1436–1441.``

:func:`restyle` recognises such a layout as a whole and writes the same words in IEEE's
order ("A. Alpha and B. Beta, “Title of the paper”, Journal Name, vol. 21, no. 4,
pp. 1436-1441, 2003."), which the parser then reads as any other reference. Nothing is
added and nothing looked up: every word of the result is the author's. It is tried only
for a reference the parser could not read as written (:func:`src.annexb.engine.build`).
"""

from __future__ import annotations

import re

from src.annexb.model import Name
from src.annexb.names import _initials, parse_authors, parse_name

_Y = r"(?:19|20)\d{2}"
_PAGES = r"(?P<p>[A-Za-z]{0,2}\d+(?:\s*[-–—]+\s*[A-Za-z]?\d+)?)"
_J = r"(?P<j>[^\d“”\"]{2,140}?)"
_MON = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
        r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?")

#: A journal and its numbers, to the end of the reference: (style, pattern).
_NUMBERS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (style, re.compile(pattern + r"\s*[.,;]?\s*$")) for style, pattern in (
        # Vancouver: "Radiother Oncol. 2019;139:18-22", "Phys Rev E. 2001 4;63(5):056502",
        # "Appl. Phys. Lett. 2 September 2013; 103 (10): 103504", "J. Appl. Phys. (2017); 121 (4): 044904"
        ("Vancouver", rf"^{_J}[.,]*\s*\(?(?:\d{{1,2}}\s+)?(?:{_MON}\s+)?(?P<y>{_Y})\)?"
                      rf"(?:\s+(?:{_MON}|\d{{1,2}}))?(?:\s+\d{{1,2}})?\s*;\s*(?P<v>\d{{1,4}})\s*"
                      rf"(?:\((?P<n>[\w\-–/ ]{{1,12}})\))?\s*:\s*{_PAGES}"),
        # MLA: "Reviews of Modern Physics 85.1 (2013): 1", "… 87.2 (2016)"
        ("MLA", rf"^{_J}[\s,]+(?P<v>\d{{1,4}})\.(?P<n>\d{{1,5}}(?:[-–]\d{{1,5}})?)\s*"
                rf"\((?P<y>{_Y})\)\s*(?::\s*{_PAGES}(?:-\d)?)?"),
        # Chicago: "Physical review letters 126, no. 1 (2021): 014801"
        ("Chicago", rf"^{_J}[\s,]+(?P<v>\d{{1,4}})\s*,\s*no\.\s*(?P<n>\d{{1,5}}(?:[-–]\d{{1,5}})?)\s*"
                    rf"\((?P<y>{_Y})\)\s*(?::\s*{_PAGES})?"),
        # "Journal Name 21 (2003): 1436-1441", "Eur. Phys. J. Plus (2022) 137:889"
        ("MLA", rf"^{_J}[\s,]+(?P<v>\d{{1,4}})\s*\((?P<y>{_Y})\)\s*:\s*{_PAGES}"),
        ("author-year", rf"^{_J}[\s,]*\((?P<y>{_Y})\)\s*,?\s*(?P<v>\d{{1,4}})\s*:\s*{_PAGES}"),
        # GB/T 7714: "Journal Name, 2003, 21(4): 1436-1441"
        ("GB/T 7714", rf"^{_J}\s*,\s*(?P<y>{_Y})\s*,\s*(?P<v>\d{{1,4}})\s*(?:\((?P<n>[\w\-–/]{{1,8}})\))?"
                      rf"\s*:\s*{_PAGES}"),
        # APA, Harvard: "Journal Name, 21(4), 1436–1441", "… , 59(3), p.627", "…, 11, pp.126-135",
        # "Applied Physics Letters, 123(4)"
        ("APA", rf"^{_J}\s*,\s*(?P<v>\d{{1,4}})\s*\((?P<n>[\w\-–/]{{1,8}})\)\s*"
                rf"(?:[,:]\s*(?:pp?\.?\s*|Article\s+)?{_PAGES})?"),
        ("APA", rf"^{_J}\s*,\s*(?P<v>\d{{1,4}})\s*,\s*(?:pp?\.?\s*|Article\s+)?{_PAGES}"),
    ))

#: After the authors, the year of an author–year style: "(2003).", ", 2003.", " 2003."
_AUTHOR_YEAR = re.compile(rf"^(?P<a>[^“”\"(]{{3,600}}?)[.,]?\s*(?:\((?P<y>{_Y})[a-z]?\)|"
                          rf"(?<=[.,]\s)(?P<y2>{_Y})[a-z]?)\s*[.,:]\s+(?P<rest>\S.*)$")
_QUOTED = re.compile(r"^(?P<a>[^“”\"]{0,600}?)[\s.,:;]*[“\"](?P<t>[^“”\"]{5,}?)[.,]?[”\"][\s.,]*"
                     r"(?P<rest>\S.*)$")
_TAIL = re.compile(r"[\s,.;]*(?:(?:https?://|www\.|(?:dx\.)?doi\.org/)\S+|\b(?:doi|DOI)\s*:?\s*10\.\S+|\b10\.\d{4,9}/\S+|"
                   r"\barXiv\s*:\s*\S+).*$")
_GBT_MARK = re.compile(r"\s*\[(?:J|C|M|D|R|S|N|P|EB|DB|CP|Z)(?:/OL)?\]")


def _names(segment: str) -> tuple[list[Name], bool] | None:
    """The authors of *segment*, every one with initials and a family name; None when it is
    not an author list. Beside the forms :func:`parse_authors` reads, MLA's: the first
    author family name first and given names in full ("Wan, Jinyu, Paul Chu, and Yi Jiao",
    "Corde, Sébastien, et al.")."""
    seg = segment.strip(" ,;.")
    if not seg or len(seg) > 600:
        return None
    # APA's ellipsis for the authors left out: "Cheng, C. M., … & Chen, B. Y."
    cut = re.search(r"[\s,]*(?:…|\.\s?\.\s?\.)[\s,]*(?:&|and)?\s*", seg)
    if cut:
        seg = seg[:cut.start()].strip(" ,;") + " et al."
    names, et_al, ok = parse_authors(seg)
    if ok and names and all(n.literal or (n.given and len(n.family.strip(".")) >= 2)
                            for n in names):
        return names, et_al
    m = re.match(r"^([^\W\d_][\w'’\-]*(?:\s[^\W\d_][\w'’\-]*)?),\s+"
                 r"([^\W\d_][\w'’.\-]*(?:\s+[^\W\d_][\w'’.\-]*){0,2}?)"
                 r"(?:(?:,\s*|\s+)(et\.?\s*al\.?|and\s+others))?(?:,\s*(.*))?$", seg, re.S)
    if not m or re.match(r"(?:and|et)\b", m.group(2)):
        return None
    first = Name(given=_initials(m.group(2)), family=m.group(1))
    more = (m.group(4) or "").strip()
    et_al = bool(m.group(3))
    others: list[Name] = []
    if more:
        if re.search(r"\bet\.?\s*al\b\.?\s*$", more):
            more, et_al = re.sub(r"[\s,]*\bet\.?\s*al\b\.?\s*$", "", more), True
        for token in re.split(r"\s*,\s*(?:and\s+|&\s*)?|\s+(?:and|&)\s+", more):
            token = re.sub(r"^(?:and|&)\s+", "", token.strip())
            if not token:
                continue
            name = parse_name(token)
            if name is None or not (name.given and len(name.family.strip(".")) >= 2):
                return None
            others.append(name)
    return [first] + others, et_al


def _written(names: list[Name], et_al: bool) -> str:
    shown = [n.plain() for n in names]
    if et_al:
        return ", ".join(shown) + " et al."
    if len(shown) <= 2:
        return " and ".join(shown)
    return ", ".join(shown[:-1]) + ", and " + shown[-1]


def _numbers(rest: str) -> tuple[str, dict[str, str]] | None:
    """(style, journal/volume/issue/pages/year) when *rest* is a journal and its numbers."""
    for style, pattern in _NUMBERS:
        m = pattern.match(rest.strip())
        if not m:
            continue
        journal = m.group("j").strip(" ,.;:")
        if len(journal) < 2 or not re.match(r"[^\W\d_]", journal) or \
                re.search(r"\b(?:vol|no|pp?)\.?$", journal, re.I) or \
                re.match(r"(?:in\s+)?Proc(?:eedings)?\b", journal, re.I):
            continue
        found = {k: (v or "").strip() for k, v in m.groupdict().items()}
        if journal.endswith(("Phys", "Lett", "Rev", "Instrum", "Sci", "Technol", "Oncol", "Med",
                             "Biol", "J", "Res", "Appl", "Commun", "Mater", "Opt")) or \
                re.search(r"\.\s", journal):
            journal += "."            # "Front. Oncol", its last period read as the layout's
        found["j"] = journal
        return style, found
    return None


def _ieee(authors: str, title: str, found: dict[str, str], year: str, tail: str) -> str:
    pages = re.sub(r"\s*[-–—]+\s*", "-", found.get("p", ""))
    parts = [authors, f"“{title.strip(' .,')}”", found["j"]]
    if found.get("v"):
        parts.append(f"vol. {found['v']}")
    if found.get("n") and re.fullmatch(r"\d+(?:[-–/]\d+)?", found["n"]):
        parts.append(f"no. {found['n']}")
    if pages:
        parts.append(("pp. " if "-" in pages else "p. ") + pages)
    if found.get("y") or year:
        parts.append(found.get("y") or year)
    return ", ".join(x for x in parts if x) + "." + tail


def _splits(text: str) -> list[int]:
    """Where a title may end in *text*: after a full stop (or ?, !) before a capital."""
    return [m.end() for m in re.finditer(r"[.?!](?=\s+[^\Wa-z\d_“\"])", text)]


def restyle(text: str) -> tuple[str, str] | None:
    """(*text* in IEEE's order, the style it was written in), or None when *text* is in
    none of the layouts above."""
    text = re.sub(r"\s+", " ", text).strip()
    label = re.match(r"\s*(?:\[\d+\]|\d{1,3}\.(?=\s+[A-Z]))\s*", text)
    if label:
        text = text[label.end():]
    tail = ""
    m = _TAIL.search(text)
    if m and m.start() > 20:
        tail = " " + m.group(0).strip(" ,;.")
        text = text[:m.start()]
    text = text.strip(" ,;")
    gbt = bool(_GBT_MARK.search(text))
    if gbt:
        text = _GBT_MARK.sub("", text, count=1)

    # A quoted title (MLA, Chicago): only the numbers are in another order
    m = _QUOTED.match(text)
    if m:
        numbers = _numbers(m.group("rest"))
        if numbers is None:
            return None
        people = _names(m.group("a")) if m.group("a").strip(" .,") else None
        authors = _written(*people) if people else m.group("a").strip(" ,;")
        return _ieee(authors, m.group("t"), numbers[1], "", tail), numbers[0]

    # Authors, the year, the title as a sentence (APA, Harvard)
    m = _AUTHOR_YEAR.match(text)
    if m:
        people = _names(m.group("a"))
        rest, year = m.group("rest"), m.group("y") or m.group("y2")
        if people and len(rest.split()) >= 3:
            authors = _written(*people)
            ends = _splits(rest)
            for end in ends:
                numbers = _numbers(rest[end:])
                if numbers:
                    return _ieee(authors, rest[:end], numbers[1], year, tail), \
                        ("Harvard" if m.group("y2") else "APA")
            # no journal: a book, a report, a paper in proceedings — the words after the
            # title, with the year at the end where the reader looks for it
            if ends:
                end = ends[0]
                after = rest[end:].strip(" .,;")
                return (f"{authors}, “{rest[:end].strip(' .,')}”, {after}, {year}.{tail}",
                        "Harvard" if m.group("y2") else "APA")
            return f"{authors}, “{rest.strip(' .,')}”, {year}.{tail}", \
                ("Harvard" if m.group("y2") else "APA")

    # Authors. Title. Journal. 2003;21(4):1436-41 (Vancouver), Journal, 2003, 21(4): 1436 (GB/T)
    # … and "Authors; Title. Journal. 1 July 2003; 21 (4): 1436–1441" (AIP's "Cite" box)
    for stop in [k.end() for k in re.finditer(r";(?=\s)", text)][:1] + _splits(text)[:8]:
        people = _names(text[:stop])
        if not people:
            continue
        rest = text[stop:].strip()
        for end in _splits(rest):
            numbers = _numbers(rest[end:])
            if numbers and (numbers[0] in ("Vancouver", "GB/T 7714", "MLA", "Chicago") or gbt):
                style = "GB/T 7714" if gbt else "AIP" if text[stop - 1] == ";" else numbers[0]
                return _ieee(_written(*people), rest[:end], numbers[1], "", tail), style
        break
    return None


__all__ = ["restyle"]
