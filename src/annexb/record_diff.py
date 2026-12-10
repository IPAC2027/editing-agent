"""What the record of the cited paper writes differently: its title, its authors.

The record is the DOI's (Crossref, DataCite) or refs.jacow.org's entry for the paper,
once the checks have settled that it is this paper. A reference's title cut short
("Modified lattice of a compact storage ring" for "… in the cSTART project at
Karlsruhe Institute of Technology"), a preprint's title, a name misspelt ("D. Xiao"
for Xiang) or written in the wrong order ("G. Colwyn" for Colwyn Gulliford) are
the author's slips. The record has its own (Crossref's "Nordhiem" for Nordheim, a
title without its subtitle), so these are suggestions for the editor, never changes.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from src.annexb.model import Outcome, Problem, Ref
from src.refcheck import people

_MATH = re.compile(r"\$|<mml|<math|\\[a-zA-Z]|<sup|<sub|<i>|&lt;")
#: "CERN Yellow Reports: Monographs, Vol. 10 (2020): High-Luminosity …": the series is
#: not the title
_SERIES = re.compile(r"^.*?\bVol\.?\s*\d+\s*(?:\(\d{4}\))?\s*:\s*", re.I)
#: More people than a reference lists by name: a collaboration's paper
_MANY = 30


@dataclass
class Record:
    title: str = ""
    persons: list[tuple[str, str]] = field(default_factory=list)   # (family, given)
    source: str = ""
    complete: bool = True          # every author listed (refs.jacow.org may cut to "et al.")


def _plain(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>?", " ", html.unescape(title or ""))).strip()


def _spelling(word: str) -> str:
    """British and American spellings alike: "optimisation"/"optimization", "colour"."""
    word = re.sub(r"is(e|ed|es|ing|ation|ations)$", r"iz\1", word)
    return re.sub(r"our$", "or", word)


def _words(title: str) -> set[str]:
    from src.refcheck.doi import content_words
    return {_spelling(w) for w in content_words(title)}


def _letters(title: str) -> str:
    from src.refcheck.doi import _tokens
    return "".join(_spelling(t) for t in _tokens(_plain(title)))


def _title(r: Ref, out: Outcome, rec: Record) -> None:
    if not (r.title and rec.title) or _MATH.search(r.title) or _MATH.search(rec.title):
        return
    theirs = _SERIES.sub("", _plain(rec.title))
    mine_w, theirs_w = _words(r.title), _words(theirs)
    if not theirs_w or theirs_w <= mine_w:
        return            # the same words, or the record's title without the subtitle
    if _letters(r.title) == _letters(theirs):
        return            # only spaces and hyphens differ ("pre-injector", "preinjector")
    # (as the record writes it: sentence case would guess at its proper nouns)
    out.problems.append(Problem(
        "REF-TITLE-RECORD", f"The {rec.source} record of this paper titles it “{theirs}”: "
        "check the title (Appendix B gives the title as published).", "title", "info"))


def _authors(r: Ref, out: Outcome, rec: Record) -> None:
    persons = rec.persons
    if not persons or len(persons) > _MANY:
        return
    readable = all(people.readable(p[0]) for p in persons)
    persons = [p for p in persons if people.readable(p[0])]
    written = [a for a in r.authors if a.family and not a.literal and people.readable(a.family)]
    if not written or not persons:
        return
    notes, taken = [], set()
    places = [people.place(a.family, persons) for a in written]
    for how, i in places:
        if how == "same":
            taken.add(i)
    for k, (a, (how, i)) in enumerate(zip(written, places)):
        if how == "same":
            taken.add(i)
        elif how == "slip" and i not in taken:
            taken.add(i)
            notes.append(f"spells {persons[i][0]}, not {a.family}")
        elif how == "order" and i not in taken:
            taken.add(i)
            given, family = persons[i][1], persons[i][0]
            notes.append(f"writes {given} {family}, not {a.plain()}")
        elif how == "" and rec.complete and readable:
            there = persons[k] if k < len(persons) and k not in taken else None
            if there:
                taken.add(k)
            notes.append(f"does not list {a.plain()}" + (
                f" (it has {there[1]} {there[0]} there)".replace("  ", " ") if there else ""))
    if not notes and not r.et_al and rec.complete and len(written) == len(r.authors) and \
            len(written) < len(persons) <= 6 and len(taken) == len(written):
        names = ", ".join(f"{g} {f}".strip() for f, g in persons)
        notes.append(f"lists {len(persons)} authors ({names}), the reference {len(written)} "
                     "(Appendix B names up to six)")
    if notes:
        out.problems.append(Problem(
            "REF-AUTHOR-RECORD", f"The {rec.source} record of this paper " + "; ".join(notes[:4])
            + ": check the authors.", "authors", "info"))


def compare(r: Ref, out: Outcome, rec: Record | None) -> None:
    """Suggestions where *rec* (surely this paper's record) differs from the reference."""
    if rec is None:
        return
    _title(r, out, rec)
    _authors(r, out, rec)


__all__ = ["Record", "compare"]
