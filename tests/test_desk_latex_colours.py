"""The LaTeX colours in the paper's source pane (``texTokens``, static/js/latex.js).

The highlighter is the page's own JavaScript, so it is run here as written,
with Node, on the cases that matter: an escaped percent sign is not a comment,
maths mode carries from one line to the next, keys of \\cite and \\label are
picked out (inside an equation too). Skipped where Node is not installed.
"""

import json
import shutil
import subprocess

import pytest

from src.desk import ui

#: The page's script, every file in the order the page loads them.
SCRIPT = "\n".join(path.read_text(encoding="utf-8") for path in ui.scripts())

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")


def _tokens(lines: list[str]) -> list[list[tuple[str, str]]]:
    script = SCRIPT
    start, end = script.index("const HL_STRUCT"), script.index("/* *text*, which starts at")
    program = script[start:end] + """
const lines = JSON.parse(process.argv[1]);
const state = {math: false};
console.log(JSON.stringify(lines.map(line =>
  texTokens(line, state).map(([a, b, c]) => [c, line.slice(a, b)]))));
"""
    run = subprocess.run(["node", "-e", program, json.dumps(lines)], capture_output=True,
                         text=True, timeout=30, check=True)
    return [[tuple(t) for t in line] for line in json.loads(run.stdout)]


def test_commands_comments_and_an_escaped_percent():
    (line,) = _tokens([r"\section{INTRODUCTION} runs at 10\% % a comment"])
    assert ("hl-struct", r"\section") in line
    assert ("hl-cmd", r"\%") in line                    # escaped: not a comment
    assert line[-1] == ("hl-com", "% a comment")


def test_maths_carries_across_lines_and_labels_are_keys():
    lines = _tokens([r"\begin{equation}", r"  E = mc^2 \label{eq:one}", r"\end{equation}",
                     "after"])
    assert ("hl-envname", "equation") in lines[0]
    assert ("hl-math", "  E = mc") in lines[1] and ("hl-key", "eq:one") in lines[1]
    assert lines[3] == []                               # back to plain text
    two = _tokens(["$$ a + b", "  = c $$ done"])
    assert ("hl-math", "  = c ") in two[1] and not any(c == "hl-math" and "done" in t
                                                        for c, t in two[1])


def test_citation_and_file_keys():
    (line,) = _tokens([r"see \cite{first,second} and \includegraphics[width=3cm]{figs/b.png}"])
    assert ("hl-key", "first,second") in line
    assert ("hl-opt", "[width=3cm]") in line and ("hl-key", "figs/b.png") in line


# ---------------------------------------------------------------------------
# A suggestion still to decide, word by word (``suggestionPieces``)
# ---------------------------------------------------------------------------

def _pieces(lines: list[dict]) -> list[list[list]]:
    """What each line of a suggestion shows: [text, same|del|ins, offset]."""
    script = SCRIPT
    start, end = script.index("function texWords"), script.index("function srcLine(")
    program = script[start:end] + """
const lines = JSON.parse(process.argv[1]);
const plan = suggestionPieces(lines);
console.log(JSON.stringify(lines.map(l => l.segs.map(s => plan.has(s) ? plan.get(s) : null))));
"""
    run = subprocess.run(["node", "-e", program, json.dumps(lines)], capture_output=True,
                         text=True, timeout=30, check=True)
    return json.loads(run.stdout)


def _reference(texts: list[str], proposed: str, **extra) -> list[dict]:
    """A whole-reference suggestion over several lines, as the desk sends it."""
    lines = [{"n": 1, "segs": [{"t": "\\bibitem{MML}"}]}]
    for k, text in enumerate(texts):
        seg = {"t": text, "id": "E004", "state": "undecided", "scope": "reference"}
        if k == 0:
            seg["first"] = True
        if k == len(texts) - 1:
            seg.update(last=True, proposed=proposed)
        seg.update(extra)
        if k == 0:
            lines[0]["segs"].append(seg)
        else:
            lines.append({"n": k + 1, "segs": [seg]})
    return lines


def test_a_rewritten_reference_shows_only_the_words_that_change():
    lines = _reference(
        ["", "    G. J. Portmann and A. Terebilo,",
         "    in Proc. PAC'05, May 2005, pp. 4009-4011.",
         "    \\url{https://jacow.org/p05/papers/FPAT077.pdf}", "", ""],
        "\n    G.~J.~Portmann and A.~Terebilo, in \\emph{Proc.\\ PAC'05}, May 2005, "
        "paper FPAT077, pp.~4009-4011.\n\n")
    shown = _pieces(lines)
    authors, venue, url, blank = shown[1][0], shown[2][0], shown[3][0], shown[4][0]

    def text(pieces, kind):
        return [p[0] for p in pieces if p[1] == kind]

    # The authors stay as written; the ties come in green, no space struck out.
    assert text(authors, "ins") == ["~", "~", "~"] and text(authors, "del") == []
    # A space that gave way to a tie is not shown: the line reads as it will.
    assert "".join(p[0] for p in authors) == "    G.~J.~Portmann and A.~Terebilo,"
    # "pp. 4009-4011." lines up with "pp.~4009-4011.", and the paper number comes before it.
    assert "paper FPAT077, " in text(venue, "ins") and "pp." in text(venue, "same")
    assert "4009-4011." in text(venue, "same") and "pp." not in text(venue, "del")
    assert text(url, "del") == ["\\url{https://jacow.org/p05/papers/FPAT077.pdf}"]
    assert blank == []                                   # no stray markers on blank lines
    # Offsets point into each line, so the source's colours can be laid over them.
    for pieces, line in ((authors, lines[1]), (venue, lines[2])):
        t = line["segs"][0]["t"]
        assert all(t[o:o + len(s)] == s for s, kind, o in pieces if kind != "ins")


def test_a_suggestion_with_nothing_in_common_keeps_the_plain_look():
    # Struck out and written anew: sharing only spaces is sharing nothing.
    assert _pieces(_reference(["mhz"], "MHz"))[0][1] is None
    assert _pieces(_reference(["    5 mhz"], "    \\qty{5}{\\mega\\hertz}"))[0][1] is None


def test_a_suggestion_partly_edited_by_hand_keeps_the_plain_look():
    lines = _reference(["", "    G. J. Portmann,", "    \\url{x}"], "\n    G.~J.~Portmann,\n")
    del lines[2]["segs"][0]["last"]                      # the last line was edited by hand
    assert all(p is None for line in _pieces(lines) for p in line)


def test_suggestions_in_the_source_are_not_styled_as_reference_cards():
    # ".ref" is a card on the References tab (border, padding): a piece of the
    # source carrying that class was boxed and overlapped the lines around it.
    assert '?" ref":""' not in SCRIPT and '" refsg"' in SCRIPT
