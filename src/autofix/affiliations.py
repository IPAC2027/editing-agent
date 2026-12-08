"""Affiliations: a US address is written without its ZIP code  (FMT-AFF-01).

JACoW affiliations give the institute, the city and the country, nothing a
letter would need on top: "Brookhaven National Laboratory, Upton, NY, USA".
The editors of IPAC'24 took the ZIP code out of 59 affiliations in the first
133 papers (LaTeX and Word); the tool suggested it once. Measured on the
author's originals against the editors' finals, of the ZIP codes this rule
finds the editors took out: IPAC'24 149 of 176 (LaTeX) and 42 of 78 (Word);
NAPAC'25 62 of 62; HIAT'25 9 of 10.

Every form seen there is handled, and only where the address ends in the USA,
so a number that is not a ZIP code is never touched:

==============================================  ==================================
written                                         becomes
==============================================  ==================================
``Ithaca, NY 14850, USA``                       ``Ithaca, NY, USA``
``Upton, NY, 11973-5000, USA``                  ``Upton, NY, USA``
``Batavia, IL, 60510 USA``                      ``Batavia, IL, USA``
``Norfolk, Virginia 23529, USA``                ``Norfolk, Virginia, USA``
``Northern Illinois University, 60115 DeKalb,   ``…, DeKalb, IL, USA``
IL, USA``
==============================================  ==================================

The state is left as the author wrote it. One function serves both paths: the
LaTeX ``\\author{}`` block (src.autofix.latex_edits) and the Word author
paragraphs (src.autofix.word_body_fixes).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHECK_ID = "FMT-AFF-01"
MESSAGE = "A US address in an affiliation is written without its ZIP code: 'Upton, NY, USA'."
RULE = "JACoW: affiliations give institute, city and country"

_STATE_CODES = ("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS "
                "MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI "
                "WY PR").split()
_STATE_NAMES = (
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut",
    "Delaware", "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa",
    "Kansas", "Kentucky", "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan",
    "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
    "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina",
    "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island",
    "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia",
    "Washington", "West Virginia", "Wisconsin", "Wyoming", "District of Columbia",
    "Puerto Rico",
)
_STATE = ("(?:" + "|".join(sorted((n.replace(" ", r"\s+") for n in _STATE_NAMES),
                                  key=len, reverse=True))
          + "|(?i:" + "|".join(_STATE_CODES) + "))")
_GAP = r"[ \t~]*,?[ \t~]*"
_USA = r"(?:USA\b|U\.\s?S\.\s?A\.|United\s+States(?:\s+of\s+America)?\b|US\b)"
_ZIP = r"\d{5}(?:-\d{4})?"

#: "NY 11973, USA", "NY, 11973 USA": the state, the ZIP code, the country.
_AFTER_STATE_RE = re.compile(rf"(?<![A-Za-z])(?P<state>{_STATE})(?![A-Za-z])"
                             rf"(?P<zip>{_GAP}{_ZIP}{_GAP})(?={_USA})")
#: "60115 DeKalb, IL, USA": the ZIP code before the city.
_BEFORE_CITY_RE = re.compile(rf"(?:(?<=[,{{])|(?<=\\\\)|^)[ \t~]*(?P<zip>{_ZIP}[ \t~]+)"
                             rf"(?=[A-Z][A-Za-z.'\- ]*,(?:[ \t~]*{_STATE},)?[ \t~]*{_USA})",
                             re.MULTILINE)


@dataclass
class ZipFix:
    start: int
    end: int
    before: str
    after: str


def zip_code_fixes(text: str) -> list[ZipFix]:
    """Where *text* (an affiliation, or a block of them) has a US ZIP code to take out."""
    fixes: list[ZipFix] = []
    for match in _AFTER_STATE_RE.finditer(text):
        start, end = match.span("zip")
        if text[start:end] != ", ":
            fixes.append(ZipFix(start, end, text[start:end], ", "))
    for match in _BEFORE_CITY_RE.finditer(text):
        start, end = match.span("zip")
        if not any(f.start < end and start < f.end for f in fixes):
            fixes.append(ZipFix(start, end, text[start:end], ""))
    return sorted(fixes, key=lambda f: f.start)


__all__ = ["CHECK_ID", "MESSAGE", "RULE", "ZipFix", "zip_code_fixes"]
