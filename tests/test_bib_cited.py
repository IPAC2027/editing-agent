"""Only the .bib entries a paper cites print, so only they are checked and edited."""
from __future__ import annotations

import json
from pathlib import Path

from src.annexb import bib
from src.parser.latex_parser import cited_keys
from src.workflow.prescreen import prescreen


def test_every_citing_command_and_every_input_file_counts(tmp_path: Path):
    (tmp_path / "sec.tex").write_text(r"As in \parencite[p.~3]{inp1} and \textcite{inp2}." "\n",
                                      encoding="utf-8")
    (tmp_path / "p.tex").write_text(
        "\\documentclass{jacow}\n\\newcommand{\\mycite}[1]{\\cite{#1}}\n\\begin{document}\n"
        "See \\cite{a, b} and \\cites[see][]{c}{d}, \\autocite*{e}, \\nocite{f}.\n"
        "% \\cite{commented}\n\\input{sec}\n\\mycite{g}\n\\end{document}\n", encoding="utf-8")
    assert cited_keys(tmp_path / "p.tex") == {"a", "b", "c", "d", "e", "f", "g", "inp1", "inp2"}


def test_nocite_star_or_no_citation_at_all_means_every_entry(tmp_path: Path):
    (tmp_path / "q.tex").write_text(r"\cite{a}\nocite{*}", encoding="utf-8")
    assert cited_keys(tmp_path / "q.tex") is None
    (tmp_path / "r.tex").write_text("No citations here.", encoding="utf-8")
    assert cited_keys(tmp_path / "r.tex") is None


BIB = """@inproceedings{alpha,
  author = {Alpha, A.},
  title = {An overview of modern control systems},
  crossref = {proc23},
  pages = {57--59},
  doi = {10.18429/JACoW-ICALEPCS2023-MO1BCO01}
}
@proceedings{proc23,
  title = {Proc. ICALEPCS'23},
  year = {2023}
}
@article{Beta,
  author = {Beta, B.},
  title = {Cited with another case},
  journal = {Phys. Rev. Accel. Beams},
  volume = {22},
  pages = {073101},
  year = {2019},
  doi = {10.1103/PhysRevAccelBeams.22.073101}
}
@article{gamma,
  author = {Gamma, G.},
  title = {Never cited},
  journal = {Physical Review Letters},
  volume = {114},
  pages = {1-2},
  year = {2014},
  doi = {10.1103/PhysRevLett.114.050511}
}
"""


def test_the_entries_that_print_are_the_cited_ones_and_their_parents():
    assert bib.cited_entries(BIB, {"alpha", "beta"}) == {"alpha", "proc23", "Beta"}
    assert bib.cited_entries(BIB, None) is None
    keys = [res.key for res in bib.check_entries(BIB, lookups=False, keys={"alpha", "proc23"})]
    assert keys == ["alpha", "proc23"]


TEX = r"""\documentclass[biblatex]{jacow}
\addbibresource{refs.bib}
\begin{document}
\title{A paper}
\author{A. Author}
\maketitle
\section{INTRODUCTION}
As shown before \cite{alpha} and \parencite{beta}.
\printbibliography
\end{document}
"""


def test_an_uncited_entry_is_neither_checked_nor_edited(tmp_path: Path):
    folder = tmp_path / "IPAC26" / "BBB003-revision-1_author"
    (folder / "Source_Files").mkdir(parents=True)
    (folder / "Source_Files" / "BBB003.tex").write_text(TEX, encoding="utf-8")
    (folder / "BibTeX_file_only_for_LaTeX_papers").mkdir()
    (folder / "BibTeX_file_only_for_LaTeX_papers" / "refs.bib").write_text(BIB, encoding="utf-8")
    paper = prescreen(folder, compile=False, git=False)
    assert {r.key for r in paper.references} == {"alpha", "proc23", "Beta"}
    note = next(f for f in paper.findings if f.check_id == "BIB-UNCITED-01")
    assert "1 of the 4 entries in refs.bib" in note.message and "gamma" in note.message
    edits = folder / "aiagent_prescreen" / "edits_bib.json"
    if edits.exists():
        text = json.loads(edits.read_text(encoding="utf-8"))
        assert "Never cited" not in json.dumps(text)          # no edit inside @article{gamma}
