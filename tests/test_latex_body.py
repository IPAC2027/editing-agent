"""The body of a LaTeX paper: figures, tables, headings, typing errors, spelling, grammar.

The rules (src.autofix.latex_body_edits) and the report-only checks
(src.checks.float_checks) are deterministic. Spelling and grammar ask the local
model; here a stand-in answers, so what is pinned is what the tool does with an
answer: the guard, the spans, and how the desk shows and keeps the result.
"""

from __future__ import annotations

import http.client
import json
import threading
import time
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from src.autofix import grammar
from src.autofix import latex_body_edits as body
from src.checks import float_checks, spelling
from src.edits import EditSet, sha256
from src.workflow.prescreen import prescreen

BODY = r"""\documentclass{jacow}
\begin{document}
\title{A Title}
\author{A. Author}
\maketitle
\section{INTRODUCTION}
\subsection{Space charge effects in the linac}
The layout is shown in Figure~\ref{fig:layout}. Figure~\ref{fig:beam} shows the beam.
The fields obey \eqref{eq:max} exactly. We solve \eqref{eq:a} and~\eqref{eq:b}, as in Eq.~\eqref{eq:c}.
\eqref{eq:max} is the main result. We used the the same set. Results are in chaos.The end.
\begin{figure}[htb]
  \centering
  \includegraphics[width=\columnwidth]{layout.png}
  \caption{Layout of the machine}
  \label{fig:layout}
\end{figure}
\begin{figure}[htb]
  \includegraphics{AAA001_f2.png}
  \caption{Beam at 10~MeV.}
  \label{fig:beam}
\end{figure}
\begin{table}[hbt]
  \centering
  \begin{tabular}{|l|c|}
  \hline\hline
  A & B \\
  \hline
  1 & 2 \\
  \hline
  \end{tabular}
  \caption{Machine parameters}
  \label{tab:p}
\end{table}
\end{document}
"""


def _applied(source: str, edits) -> str:
    editset, dropped = EditSet.build(source, "x.tex", list(edits))
    assert not dropped
    return editset.apply(source)


# ---------------------------------------------------------------------------
# Figures and equations cited in running text
# ---------------------------------------------------------------------------

def test_figure_in_mid_sentence_becomes_fig_but_not_at_a_sentence_start():
    edits = body.figure_callout_edits(BODY)
    assert [(e.before, e.after) for e in edits] == [("Figure~", "Fig.~")]
    text = _applied(BODY, edits)
    assert "shown in Fig.~\\ref{fig:layout}. Figure~\\ref{fig:beam} shows" in text


def test_plural_figures_and_a_line_break_before_the_callout():
    source = "\\begin{document}\nas seen in\nFigures \\ref{a} and~\\ref{b}, and\n\\end{document}"
    edits = body.figure_callout_edits(source)
    assert [e.after for e in edits] == ["Figs.~"]


def test_a_bare_eqref_is_named_once_per_list_and_in_full_to_start_a_sentence():
    edits = body.equation_callout_edits(BODY)
    afters = [e.after for e in edits]
    assert afters == ["Eq.~\\eqref{eq:max}", "Eqs.~\\eqref{eq:a}", "Equation~\\eqref{eq:max}"]


def test_callouts_in_comments_and_maths_are_left_alone():
    source = ("\\begin{document}\n% shown in Figure~\\ref{a}\n"
              "$x = \\eqref{b}$ and so in Figure~\\ref{c}\n\\end{document}")
    assert [e.start for e in body.figure_callout_edits(source)] == [source.rindex("Figure")]
    assert body.equation_callout_edits(source) == []


# ---------------------------------------------------------------------------
# Subsection headings
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("heading, wanted", [
    ("Correcting for space-charge effects", "Correcting for Space-Charge Effects"),
    ("A top-to-bottom model", "A Top-to-Bottom Model"),
    ("Vector potential due to external EM fields", "Vector Potential due to External EM Fields"),
    ("X-ray beam diagnostics", "X-ray Beam Diagnostics"),
    ("Results at 10 mm and rf power", "Results at 10 mm and rf Power"),
    (r"Beam $\beta$ function with \emph{new} optics",
     r"Beam $\beta$ Function with \emph{New} Optics"),
    ("using the GPU", "Using the GPU"),
    ("Already In Title Case", "Already In Title Case"),
])
def test_title_case(heading: str, wanted: str):
    assert body.title_case(heading) == wanted


def test_subsection_and_third_level_headings_are_recased_not_sections():
    """Sections are set in capitals by the class; third-level headings take
    initial capitals like subsections (JACoW)."""
    source = ("\\begin{document}\n\\section{introduction}\n\\subsection{Data collection}\n"
              "\\subsubsection{data reduction}\n\\end{document}")
    assert [(e.before, e.after) for e in body.heading_case_edits(source)] == [
        ("Data collection", "Data Collection"), ("data reduction", "Data Reduction")]


TABLES = r"""\documentclass{jacow}\begin{document}
\begin{table}[t!]\centering
\caption{LHC design, achieved and Run~3 target Pb beam parameters at the start of collisions~\cite{a}.}
\label{t1}\begin{tabular}{c}\end{tabular}\end{table}
\begin{table}\caption{Beam size in mm for x and y with rms values}\end{table}
\begin{table}\caption{Parameters. The values for both planes are shown.}\end{table}
\begin{figure}\caption{beam size in the ring.}\end{figure}
\end{document}"""


def test_a_table_caption_is_a_heading_in_title_case():
    """IPAC'24: editors put single-sentence table captions in Title Case 232 times of 351."""
    pairs = [(e.before, e.after) for e in body.table_caption_case_edits(TABLES)]
    assert pairs == [
        ("design, achieved", "Design, Achieved"),            # a run stops at Run~3 ...
        ("target Pb beam parameters at the start of collisions",
         "Target Pb Beam Parameters at the Start of Collisions"),   # ... and before the stop
        ("size in mm for x and y with rms values", "Size in mm for x and y with rms Values"),
    ]
    assert {e.check_id for e in body.table_caption_case_edits(TABLES)} == {"BODY-TAB-03"}


def test_title_case_runs_never_cover_a_unit_or_maths():
    runs = body.title_case_runs(r"final settings for the 6.8~$Z$~TeV ion run")
    assert [after for _, _, after in runs] == ["Final Settings", "Ion Run"]


# ---------------------------------------------------------------------------
# Figure captions
# ---------------------------------------------------------------------------

def test_a_figure_caption_gains_a_full_stop_as_an_insertion():
    edits = body.figure_caption_edits(BODY)
    assert len(edits) == 1
    edit = edits[0]
    assert (edit.before, edit.after, edit.start == edit.end) == ("", ".", True)
    assert "\\caption{Layout of the machine.}" in _applied(BODY, edits)


def test_the_full_stop_never_competes_with_a_unit_fix_in_the_caption():
    from src.autofix.latex_edits import unit_edits

    source = ("\\documentclass{jacow}\\begin{document}\n\\begin{figure}\n"
              "\\caption{Beam at 10 MeV\\label{f}}\n\\end{figure}\n\\end{document}")
    edits = body.figure_caption_edits(source) + unit_edits(source)
    text = _applied(source, edits)
    assert "MeV.\\label{f}}" in text or "MeV}.\\label{f}}" in text


def test_table_captions_and_captions_already_ending_are_left_alone():
    source = ("\\begin{document}\n\\begin{figure}\\caption{Done (see text).}\\end{figure}\n"
              "\\begin{table}\\caption{Machine parameters}\\begin{tabular}{c}a\\end{tabular}"
              "\\end{table}\n\\end{document}")
    assert body.figure_caption_edits(source) == []


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

def test_a_caption_below_moves_above_with_its_label_and_the_rules_go_booktabs():
    edits = body.table_edits(BODY)
    assert [e.check_id for e in edits] == ["BODY-TAB-01"]
    text = _applied(BODY, edits)
    table = text[text.index("\\begin{table}"):text.index("\\end{table}")]
    # The move covers the caption, so it carries the caption's Title Case (BODY-TAB-03).
    assert table.index("\\caption{Machine Parameters}") < table.index("\\label{tab:p}") \
        < table.index("\\begin{tabular}")
    assert "Title Case" in edits[0].message
    assert body.table_caption_case_edits(BODY) == []
    assert "\\begin{tabular}{lc}" in table
    assert table.count("\\toprule") == 1 and "\\hline" not in table
    assert table.index("\\toprule") < table.index("\\midrule") < table.index("\\bottomrule")
    assert table.index("\\centering") < table.index("\\caption")


def test_rules_alone_when_the_caption_is_already_above():
    source = ("\\documentclass{jacow}\\begin{document}\n\\begin{table}\n\\caption{T}\n"
              "\\begin{tabular}{ll}\\hline a & b \\\\ \\hline c & d \\\\ \\hline\\end{tabular}\n"
              "\\end{table}\n\\end{document}")
    edits = body.table_edits(source)
    assert [e.check_id for e in edits] == ["BODY-TAB-02"]
    assert ("\\toprule a & b \\\\ \\midrule c & d \\\\ \\bottomrule"
            in _applied(source, edits))


def test_no_booktabs_suggestion_without_booktabs_but_the_caption_still_moves():
    source = BODY.replace("{jacow}", "{article}")
    edits = body.table_edits(source)
    assert [e.check_id for e in edits] == ["BODY-TAB-01"]
    assert "\\hline" in edits[0].after
    finding = float_checks.table_rules(source)[0]
    assert "does not load booktabs" in finding.message


def test_vertical_lines_stay_when_a_multicolumn_draws_its_own():
    source = ("\\documentclass{jacow}\\begin{document}\n\\begin{table}\\caption{T}\n"
              "\\begin{tabular}{|l|l|}\\hline \\multicolumn{2}{|c|}{x} \\\\ \\hline"
              "\\end{tabular}\\end{table}\n\\end{document}")
    edit = body.table_edits(source)[0]
    assert "{|l|l|}" not in edit.before and "|" not in edit.before.split("\\hline")[0]


# ---------------------------------------------------------------------------
# Typing errors
# ---------------------------------------------------------------------------

def test_doubled_words_and_a_missing_space():
    edits = body.typo_edits(BODY)
    assert [(e.check_id, e.before, e.after) for e in edits] == [
        ("BODY-TYPO-01", "the the", "the"),
        ("BODY-TYPO-02", "chaos.The", "chaos. The"),
    ]


@pytest.mark.parametrize("text", [
    "we know that that is so",
    "and \\cite{a} and more",
    "the end of the\n\nthe start",
    "see www.Example.com for it",
    "where $a.Bcd$ holds",
])
def test_typos_that_are_not(text: str):
    assert body.typo_edits(f"\\begin{{document}}\n{text}\n\\end{{document}}") == []


def test_a_doubled_word_keeps_the_first_capital():
    edits = body.typo_edits("\\begin{document}\nok. The\nthe beam\n\\end{document}")
    assert [(e.before, e.after) for e in edits] == [("The\nthe", "The")]


# ---------------------------------------------------------------------------
# Report-only checks
# ---------------------------------------------------------------------------

def test_a_table_nobody_cites_is_reported():
    findings = float_checks.unreferenced_floats(BODY)
    assert [f.message.split(" is never")[0] for f in findings] == ["Table 1 (\\label{tab:p})"]
    assert findings[0].line == BODY[:BODY.index("\\caption{Machine")].count("\n") + 1


def test_a_float_cited_by_its_written_number_counts_and_one_citing_itself_does_not():
    source = ("\\begin{document}\nAs Figs. 1 and 2 show.\n"
              "\\begin{figure}\\caption{A}\\end{figure}\n"
              "\\begin{figure}\\caption{B}\\label{b}\\end{figure}\n"
              "\\begin{figure}\\caption{C, unlike Fig.~\\ref{c}}\\label{c}\\end{figure}\n"
              "\\end{document}")
    findings = float_checks.unreferenced_floats(source)
    assert [f.message.split(" (")[0] for f in findings] == ["Figure 3"]


def test_figure_files_not_named_after_the_paper():
    finding = float_checks.figure_file_names(BODY, "AAA001")[0]
    assert finding.original == "layout.png" and "1 are not" in finding.message
    assert float_checks.figure_file_names(BODY, "main") == []


# ---------------------------------------------------------------------------
# Spelling: the word lists find candidates, the model judges them
# ---------------------------------------------------------------------------

SPELL = ("\\begin{document}\nThe Acceleartor uses sextupoles, as Hidaka showed; "
         "the acceleartor of the LINAC.\n\\end{document}")


def test_candidates_are_unknown_words_of_running_text():
    found = dict(spelling.candidates(SPELL))
    assert set(found) == {"acceleartor", "hidaka"}
    assert len(found["acceleartor"]) == 2


def test_affiliations_are_checked_but_surnames_after_initials_are_not():
    source = ("\\author{A. B. Hidakaa\\thanks{x@lab.gov}, Facility for Rare Isotope Beams, "
              "Michgan State University}\n\\begin{document}\nSome text.\n\\end{document}")
    found = dict(spelling.candidates(source))
    assert "michgan" in found and "hidakaa" not in found


def test_a_misspelling_the_model_confirms_becomes_a_suggestion_at_each_place():
    def ask(word, where):
        return {"misspelled": word == "acceleartor", "correction": "accelerator"}

    edits, findings = spelling.spelling_edits(SPELL, ask=ask, file="x.tex")
    assert [(e.before, e.after, e.check_id) for e in edits] == [
        ("Acceleartor", "Accelerator", "SPELL-01"), ("acceleartor", "accelerator", "SPELL-01")]
    assert all(e.tier.value == "suggest" and e.evidence.source == "llm" for e in edits)
    assert findings == []


@pytest.mark.parametrize("answer", [
    {"misspelled": True, "correction": "accelerating"},     # too far from the word
    {"misspelled": True, "correction": "acceleartors"},     # not a word itself
    {"misspelled": True, "correction": "an accelerator"},   # not one word
    {"misspelled": False, "correction": "accelerator"},
])
def test_the_guard_on_the_models_correction(answer: dict):
    assert spelling.correction("acceleartor", answer) == ""


def test_a_model_that_does_not_answer_is_asked_once_and_reported():
    calls = []

    def ask(word, where):
        calls.append(word)
        raise ConnectionError("refused")

    edits, findings = spelling.spelling_edits(SPELL, ask=ask)
    assert edits == [] and len(calls) == 1
    assert [f.check_id for f in findings] == ["SPELL-00"]


def test_only_so_many_words_go_to_the_model():
    edits, findings = spelling.spelling_edits(
        SPELL, ask=lambda w, c: {"misspelled": False}, limit=1)
    assert "first 1 of 2" in findings[0].message


# ---------------------------------------------------------------------------
# Grammar: the guard on what the model may change
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("before, after", [
    ("a frequent tuning tasks", "a frequent tuning task"),
    ("modulations one the dispersion", "modulations on the dispersion"),
    ("quarupole ramp offsets", "quadrupole ramp offsets"),
    ("The damages have", "The damage has"),
    ("experiment conditions", "experimental conditions"),
    ("all the phase", "all phases"),
    ("super conducting", "superconducting"),
    ("photo- cathodes", "photocathodes"),
    ("chaos.The", "chaos. The"),
    ("comparison there is", "comparison. There is"),
    ("The next version charge selector", "The next version of the charge selector"),
    ("has been being designed", "is being designed"),
    ("find find", "find"),
    ("the particles tunes", "the particles' tunes"),
])
def test_grammar_fixes_that_pass(before: str, after: str):
    assert grammar.acceptable(f"Some text: {before} and more.", before, after)


@pytest.mark.parametrize("before, after", [
    ("transversely polarized light", "transversely polarized electrons"),   # meaning
    ("alongside the must be tuned", "alongside the [missing word] must be tuned"),
    ("has taken down", "took down"),                                        # tense
    ("the beam is stable", "the beam is not stable"),                       # negation
    ("measured with the probe", "measured without the probe"),              # opposite
    ("the colour of", "the color of"),                                      # spelling variant
    ("is 5 mm", "is 6 mm"),                                                 # a number
    (r"the \emph{beam}", r"the \emph{beams}"),                              # LaTeX
    ("A and B", "A or B"),                                                  # a conjunction
])
def test_grammar_fixes_that_are_refused(before: str, after: str):
    assert not grammar.acceptable(f"Some text: {before} and more.", before, after)


def test_a_fix_must_sit_once_and_as_whole_words():
    assert not grammar.acceptable("used as overlay and as overlay", "as overlay",
                                  "as an overlay")
    # "was overlay" is not a second "as overlay".
    assert grammar.acceptable("it was overlay, used as overlay", "as overlay",
                              "as an overlay")


GRAMMAR_TEX = r"""\documentclass{jacow}
\begin{document}
\section{Introduction}
This paper describe a frequent tuning tasks of the injector, as the
operators performs them every day at the facility, with $x = a tasks$ in it.

\begin{figure}
\caption{A figure caption with a tasks problem that is long enough to count.}
\end{figure}
Short one.
\end{document}
"""


def test_paragraphs_are_running_text_only():
    spans = grammar.paragraphs(GRAMMAR_TEX)
    assert len(spans) == 1
    assert GRAMMAR_TEX[spans[0][0]:spans[0][1]].startswith("This paper describe")


def test_grammar_edits_map_back_to_the_source_and_keep_their_ids():
    def ask(paragraph):
        return [
            {"before": "a frequent tuning tasks", "after": "a frequent tuning task"},
            {"before": "the operators performs", "after": "the operators perform"},
            {"before": "a tasks", "after": "a task"},           # inside maths: refused
            {"before": "describe a", "after": "describe the"},  # overlaps the first: dropped
        ]
    seen = []
    edits, summary = grammar.grammar_edits(GRAMMAR_TEX, file="x.tex", ask=ask,
                                           progress=lambda d, t: seen.append((d, t)))
    assert [(e.before, e.after) for e in edits] == [
        ("a frequent tuning tasks", "a frequent tuning task"),
        ("the\noperators performs", "the operators perform")]
    assert summary["paragraphs"] == 1 and summary["proposed"] == 4 and summary["kept"] == 2
    assert seen == [(1, 1)]
    again, _ = grammar.grammar_edits(GRAMMAR_TEX, ask=ask)
    assert [e.id for e in again] == [e.id for e in edits]
    assert all(e.id.startswith("G") for e in edits)


def test_a_fix_overlapping_one_of_the_papers_own_edits_is_dropped():
    start = GRAMMAR_TEX.index("describe")
    edits, _ = grammar.grammar_edits(
        GRAMMAR_TEX, taken=[(start, start + 3)],
        ask=lambda p: [{"before": "This paper describe", "after": "This paper describes"}])
    assert edits == []


def test_a_single_paragraph_with_no_answer_is_an_error_not_an_empty_result():
    def ask(paragraph):
        raise ConnectionError("refused")

    with pytest.raises(RuntimeError, match="did not answer"):
        grammar.grammar_edits(GRAMMAR_TEX, ask=ask)


def test_a_model_that_never_answers_stops_the_check():
    source = GRAMMAR_TEX.replace("Short one.", GRAMMAR_TEX.split("\n\n")[0].split("\n", 3)[3])

    def ask(paragraph):
        raise ConnectionError("refused")

    with pytest.raises(ConnectionError):
        grammar.grammar_edits(source + "\n\nAnother paragraph of running text that is long "
                              "enough to be sent to the model for checking.\n", ask=ask)


# ---------------------------------------------------------------------------
# Through preparation and the desk
# ---------------------------------------------------------------------------

@pytest.fixture()
def body_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "IPAC26" / "AAA001-revision-1_author"
    (folder / "Source_Files").mkdir(parents=True)
    (folder / "Source_Files" / "AAA001.tex").write_text(BODY, encoding="utf-8")
    prescreen(folder, compile=False, git=False)
    return folder


def test_preparing_a_paper_offers_the_body_suggestions_and_reports(body_folder: Path):
    out = body_folder / "aiagent_prescreen"
    edits = json.loads((out / "edits.json").read_text(encoding="utf-8"))["edits"]
    checks = {e["check_id"] for e in edits}
    assert {"BODY-FIG-01", "BODY-EQ-01", "BODY-HEAD-01", "BODY-CAP-01", "BODY-TAB-01",
            "BODY-TYPO-01", "BODY-TYPO-02"} <= checks
    assert all(e["tier"] == "suggest" for e in edits if e["check_id"].startswith("BODY-"))
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    found = {f["check_id"] for f in report["findings"]}
    assert {"FLOAT-REF-01", "FIG-NAME-01", "TABLE-RULES-01"} <= found


def test_accepted_body_suggestions_propose_their_tags(body_folder: Path):
    from src.desk.paper_view import view
    from src.desk.state import ReviewState

    data = view(body_folder)
    state = ReviewState.load(body_folder)
    for card in data["decisions"]:
        if card["check_id"] in ("BODY-HEAD-01", "BODY-TAB-01", "BODY-FIG-01"):
            state.decide(card["id"], "accepted")
    state.save(body_folder)
    proposed = view(body_folder)["tags"]["proposed"]
    assert {"TC02", "TC03", "TC09", "TC08"} <= set(proposed)


def _grammar_file(folder: Path, after: str = "the same sets") -> Path:
    from src.desk.paper import Paper

    paper = Paper(folder)
    assert paper.source_path is not None
    taken = [(e.start, max(e.end, e.start + 1)) for e in paper.editset.edits]
    edits, summary = grammar.grammar_edits(
        paper.source, file=paper.source_path.name, taken=taken,
        ask=lambda p: [{"before": "same set", "after": after.split(" ", 1)[1]}]
        if "same set" in p else [])
    assert edits, "the stand-in fix should have been kept"
    return grammar.write(folder / "aiagent_prescreen", paper.source, paper.source_path.name,
                         edits, summary, model="stand-in")


def test_the_desk_shows_grammar_suggestions_beside_the_papers_own(body_folder: Path):
    from src.desk.paper import Paper, compose
    from src.desk.paper_view import view
    from src.desk.state import ReviewState

    _grammar_file(body_folder)
    data = view(body_folder)
    cards = [d for d in data["decisions"] if d["check_id"] == "GRAMMAR-01"]
    assert len(cards) == 1 and cards[0]["scope"] == "body"
    assert data["grammar"]["shown"] == 1 and data["grammar"]["model"] == "stand-in"
    state = ReviewState.load(body_folder)
    state.decide(cards[0]["id"], "accepted")
    state.save(body_folder)
    assert "the same sets." in compose(Paper(body_folder))


def test_grammar_made_on_another_version_of_the_source_is_not_shown(body_folder: Path):
    from src.desk.paper_view import view

    path = _grammar_file(body_folder)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["source_sha256"] = sha256("something else")
    path.write_text(json.dumps(data), encoding="utf-8")
    shown = view(body_folder)
    assert shown["grammar"]["stale"] is True
    assert not [d for d in shown["decisions"] if d["check_id"] == "GRAMMAR-01"]


def test_preparing_again_keeps_grammar_and_its_decision_while_the_source_is_the_same(
        body_folder: Path):
    from src.desk.reprepare import prepare_keeping_work
    from src.desk.state import ReviewState

    path = _grammar_file(body_folder)
    edit_id = json.loads(path.read_text(encoding="utf-8"))["edits"][0]["id"]
    state = ReviewState.load(body_folder)
    state.decide(edit_id, "accepted")
    state.save(body_folder)

    prepare_keeping_work(body_folder, lambda f: prescreen(f, compile=False, git=False))
    assert path.is_file()
    assert ReviewState.load(body_folder).decision_for(edit_id) == "accepted"

    tex = body_folder / "Source_Files" / "AAA001.tex"
    tex.write_text(tex.read_text(encoding="utf-8") + "% changed\n", encoding="utf-8")
    prescreen(body_folder, compile=False, git=False)
    assert not path.exists()


@pytest.fixture()
def grammar_desk(body_folder: Path, tmp_path: Path, monkeypatch):
    from src.desk.server import DeskHandler, JobRunner

    monkeypatch.setattr(grammar, "ask_model", lambda p: [
        {"before": "same set", "after": "same sets"}] if "same set" in p else [])

    def start(llm: bool) -> int:
        handler = partial(DeskHandler, root=body_folder.parent, jobs=JobRunner(llm=llm),
                          home=tmp_path / "home")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return httpd.server_address[1]

    servers: list[ThreadingHTTPServer] = []
    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


def _call(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers={
        "Host": f"127.0.0.1:{port}", "Content-Type": "application/json",
        "Origin": f"http://127.0.0.1:{port}"})
    response = conn.getresponse()
    data = json.loads(response.read() or b"{}")
    conn.close()
    return response.status, data


def test_the_grammar_check_needs_the_model(grammar_desk, body_folder: Path):
    port = grammar_desk(False)
    status, data = _call(port, "POST", "/api/grammar", {"folder": str(body_folder)})
    assert status == 400 and "local model" in data["error"]
    from urllib.parse import quote
    _, paper = _call(port, "GET", "/api/paper?folder=" + quote(str(body_folder)))
    assert paper["grammar"]["available"] is False


def test_the_grammar_check_runs_in_the_background_and_its_fixes_appear(
        grammar_desk, body_folder: Path):
    from urllib.parse import quote

    port = grammar_desk(True)
    status, data = _call(port, "POST", "/api/grammar", {"folder": str(body_folder)})
    assert status == 200
    job_id = data["job"]["id"]
    for _ in range(100):
        _, job = _call(port, "GET", "/api/job?id=" + job_id)
        if job.get("finished"):
            break
        time.sleep(0.05)
    assert job["finished"] and not job["errors"]
    _, paper = _call(port, "GET", "/api/paper?folder=" + quote(str(body_folder)))
    assert paper["grammar"]["shown"] == 1 and paper["grammar"]["job"] is None
    assert any(d["check_id"] == "GRAMMAR-01" and d["after"] == "same sets"
               for d in paper["decisions"])
