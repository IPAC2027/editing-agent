"""FMT-AFF-01: a US address in an affiliation is written without its ZIP code."""
from __future__ import annotations

import pytest

from src.autofix.affiliations import zip_code_fixes
from src.autofix.latex_edits import affiliation_zip_edits


def _fixed(text: str) -> str:
    for fix in sorted(zip_code_fixes(text), key=lambda f: -f.start):
        text = text[:fix.start] + fix.after + text[fix.end:]
    return text


@pytest.mark.parametrize("written, wanted", [
    # Every form the editors of IPAC'24 corrected
    ("Cornell University, Ithaca, NY 14850, USA", "Cornell University, Ithaca, NY, USA"),
    ("BNL, NSLS-II, Upton, NY, 11973-5000, USA}", "BNL, NSLS-II, Upton, NY, USA}"),
    ("Fermilab, Batavia Il, 60510 USA", "Fermilab, Batavia Il, USA"),
    ("Old Dominion University, Norfolk, Virginia 23529, USA",
     "Old Dominion University, Norfolk, Virginia, USA"),
    ("Stony Brook University, New York 11794, U.S.A.", "Stony Brook University, New York, U.S.A."),
    ("Northern Illinois University,60115 DeKalb, IL, USA",
     "Northern Illinois University,DeKalb, IL, USA"),
    ("Los Alamos National Laboratory, Los Alamos NM, 87545, USA",
     "Los Alamos National Laboratory, Los Alamos NM, USA"),
    # Left alone: no ZIP code, not the USA, a street number
    ("Brookhaven National Laboratory, Upton, NY, USA", "Brookhaven National Laboratory, Upton, NY, USA"),
    ("DESY, 22607 Hamburg, Germany", "DESY, 22607 Hamburg, Germany"),
    ("PSI, CH-5232 Villigen PSI, Switzerland", "PSI, CH-5232 Villigen PSI, Switzerland"),
    ("Tsinghua University, Beijing 100084, China", "Tsinghua University, Beijing 100084, China"),
    ("ANL, 9700 S. Cass Ave, Lemont, IL 60439, USA", "ANL, 9700 S. Cass Ave, Lemont, IL, USA"),
])
def test_zip_codes(written: str, wanted: str):
    assert _fixed(written) == wanted


def test_latex_reads_the_whole_author_block_and_affil_commands_not_comments():
    source = ("\\author{A. Alpha\\thanks{alpha@bnl.gov}, BNL, Upton, NY 11973, USA \\\\\n"
              "B. Beta, SLAC, Menlo Park, CA 94025, USA}\n"
              "\\affil[1]{Northern Illinois University, 60115 DeKalb, IL, USA}\n"
              "% \\affil[2]{Argonne, Lemont, IL 60439, USA}\n")
    start = source.index("{") + 1
    end = source.index("}\n\\affil") 
    edits = affiliation_zip_edits(source, (start, end))
    assert [(e.before, e.after) for e in edits] == [
        (" 11973, ", ", "), (" 94025, ", ", "), ("60115 ", "")]
    assert {(e.check_id, e.tier.value) for e in edits} == {("FMT-AFF-01", "suggest")}
