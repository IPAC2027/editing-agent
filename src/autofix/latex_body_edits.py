r"""Suggestions for the body of a LaTeX paper: figures, tables, headings, typos.

Each rule was measured before it was built, on the 177 LaTeX papers of NAPAC2025
and HIAT2025, by running it on the author's original and looking in the editors'
final version for the same change:

==============  ============================================  =====================
BODY-FIG-01     "Figure~\ref" mid-sentence -> "Fig.~\ref"     editors did it 81%
BODY-HEAD-01    subsection (and third-level) heading in       about 90%
                Title Case
BODY-CAP-01     a figure caption ends with a full stop        89%
BODY-TAB-01     a table caption goes above the table          9 of 9
BODY-TAB-02     \hline -> booktabs rules                      63% (NAPAC; HIAT 0%)
BODY-TAB-03     a table caption in Title Case                 66% (IPAC'24), 73% (NAPAC)
BODY-EQ-01      \eqref without "Eq." -> "Eq.~\eqref"          20 of 20
BODY-TYPO-01    a doubled word ("the the")                    37 found, 3 fixed:
                                                              the rest were missed
BODY-TYPO-02    no space after a full stop ("chaos.The")      3 found
==============  ============================================  =====================

Every one is a suggestion (:attr:`Tier.SUGGEST`): the editor accepts or keeps
each, and can reword it. Like the other generators they scan the unmodified
source and never touch maths, comments, labels or citations.

Rules that were measured and *not* built: full stops on table captions (editors
added one 0 times in 62), upright subscripts in maths (17%), and overfull lines
in the build log (barely related to the editors' layout tags).
"""

from __future__ import annotations

import re

from src.autofix.latex_edits import _CANONICAL_UNITS, _JACOW_CLASS_RE
from src.edits import Confidence, Edit, Tier
from src.parser import latex_body as lb


def _edit(source: str, start: int, end: int, after: str, *, check_id: str,
          message: str, rule: str, file: str,
          confidence: Confidence = Confidence.LIKELY) -> Edit | None:
    before = source[start:end]
    if before == after:
        return None
    return Edit(check_id=check_id, tier=Tier.SUGGEST, confidence=confidence, file=file,
                start=start, end=end, before=before, after=after, message=message,
                rule=rule)


def _text_regions(source: str) -> str:
    """The comment-masked source with everything outside running text blanked,
    but commands kept, so a rule can match ``Figure~\\ref{…}``."""
    start, end = lb.body_span(source)
    masked = lb.mask_comments(source)
    blank = [(0, start), (end, len(source))]
    blank += [m.span() for m in lb._NON_PROSE_ENV_RE.finditer(masked)]
    blank += [m.span() for m in lb._INLINE_MATH_RE.finditer(masked)]
    for name in ("title", "author"):
        span = lb.command_arg_span(source, name)
        if span:
            blank.append(span)
    return lb._blank(masked, blank)


def _previous_char(text: str, position: int) -> tuple[str, bool]:
    """The last character before *position* that is not a space or tie, and
    whether a blank line (a new paragraph) lies in between."""
    index = position - 1
    newlines = 0
    while index >= 0 and text[index] in " \t\n~":
        newlines += text[index] == "\n"
        index -= 1
    return (text[index] if index >= 0 else ""), newlines > 1


_ABBREVIATION_END = re.compile(r"(?:\be\.g|\bi\.e|\bcf|\bvs|\bRefs?|\bal|\bapprox)\.$")


def _starts_sentence(text: str, position: int) -> bool:
    char, new_paragraph = _previous_char(text, position)
    if new_paragraph or not char:
        return True
    if char in ".!?":
        cut = text[max(0, position - 12):position].rstrip(" \t\n~")
        return not _ABBREVIATION_END.search(cut)
    return False


# ---------------------------------------------------------------------------
# "Figure~\ref" in mid-sentence  (BODY-FIG-01)
# ---------------------------------------------------------------------------

_FIGURE_REF_RE = re.compile(r"(?<![A-Za-z\\])(Figures?)(~|[ \t]+|[ \t]*\n[ \t]*)(?=\\ref\s*\{)")


def figure_callout_edits(source: str, file: str = "") -> list[Edit]:
    r"""``Figure~\ref{x}`` in the middle of a sentence becomes ``Fig.~\ref{x}``.

    Only after a lower-case letter, a comma, a semicolon, a colon or a closing
    parenthesis, which is where the editors made the change four times in five.
    The other direction ("Fig." starting a sentence) stays a finding
    (TXT-FIG-01).
    """
    text = _text_regions(source)
    edits: list[Edit] = []
    for match in _FIGURE_REF_RE.finditer(text):
        char, new_paragraph = _previous_char(text, match.start())
        if new_paragraph or not char or char not in "abcdefghijklmnopqrstuvwxyz,;:)":
            continue
        word = "Figs." if match.group(1) == "Figures" else "Fig."
        edit = _edit(source, match.start(), match.end(), word + "~",
                     check_id="BODY-FIG-01",
                     message=(f"Within a sentence a figure is cited as '{word}~1'; "
                              "'Figure' is written in full only at the start of one."),
                     rule="JACoW: 'Fig.' in running text, 'Figure' to start a sentence",
                     file=file)
        if edit:
            edits.append(edit)
    return edits


# ---------------------------------------------------------------------------
# \eqref without "Eq."  (BODY-EQ-01)
# ---------------------------------------------------------------------------

_EQREF_RE = re.compile(r"\\eqref\s*\{[^{}]*\}")
_NAMED_BEFORE = re.compile(r"(?i)(?:\beqs?\.|\beqns?\.?|\bequations?)\s*(?:~|\\,|\\ )?\s*\(?\s*$")
_LIST_BEFORE = re.compile(r"\\eqref\s*\{[^{}]*\}\s*(?:,|\band\b|\bor\b|\bto\b|-{1,3}|\u2013)\s*~?\s*$")
_LIST_AFTER = re.compile(r"\s*(?:,|\band\b|\bor\b|\bto\b|-{1,3}|\u2013)\s*~?\s*\\eqref\b")


def equation_callout_edits(source: str, file: str = "") -> list[Edit]:
    r"""``\eqref{x}`` with no "Eq." before it becomes ``Eq.~\eqref{x}``.

    ``Equation~\eqref{x}`` at the start of a sentence, ``Eqs.`` before a list
    ("\eqref{a} and \eqref{b}" names the pair once). A reference already named
    ("Eq.", "equation") is left to the finding TXT-EQ-01.
    """
    text = _text_regions(source)
    edits: list[Edit] = []
    for match in _EQREF_RE.finditer(text):
        before = text[max(0, match.start() - 48):match.start()]
        if _NAMED_BEFORE.search(before) or _LIST_BEFORE.search(before):
            continue
        plural = bool(_LIST_AFTER.match(text, match.end()))
        if _starts_sentence(text, match.start()):
            word = "Equations" if plural else "Equation"
        else:
            word = "Eqs." if plural else "Eq."
        edit = _edit(source, match.start(), match.end(), f"{word}~{match.group(0)}",
                     check_id="BODY-EQ-01",
                     message=(f"An equation is cited with its name: '{word}~(1)'. "
                              "\\eqref prints only the number in parentheses."),
                     rule="JACoW: 'Eq. (1)' in running text, 'Equation (1)' to start "
                          "a sentence",
                     file=file)
        if edit:
            edits.append(edit)
    return edits


# ---------------------------------------------------------------------------
# Subsection headings in Title Case  (BODY-HEAD-01)
# ---------------------------------------------------------------------------

#: Left as written wherever they are not the first word: articles, short
#: conjunctions and prepositions, and the longer words editors were seen to
#: leave lower-case ("due to", "within", "using").
_SMALL_WORDS = frozenset(
    "a an and as at but by for from in into nor of on onto or per the to via vs "
    "versus with upon due within using without".split())
#: Lower-case abbreviations that must not gain a capital ("rf" is not "Rf").
_LOWER_ABBREVIATIONS = frozenset("rf dc ac cw rms fwhm etc vs al".split())

_HEAD_RE = re.compile(r"\\(?P<level>(?:sub)?subsection)\*?\s*(?:\[[^\]]*\]\s*)?\{")
_HEAD_WORD_RE = re.compile(r"(?<![\\A-Za-z0-9'\u2019-])[A-Za-z][A-Za-z'\u2019]*"
                           r"(?:-[A-Za-z][A-Za-z'\u2019]*)*(?![A-Za-z0-9])")


def _cased(word: str, first: bool) -> str:
    if not first and word.lower() in _SMALL_WORDS:
        return word
    if word.lower() in _LOWER_ABBREVIATIONS or word in _CANONICAL_UNITS:
        return word
    parts = word.split("-")
    if len(parts) > 1 and len(parts[0]) == 1:
        return word                          # X-ray, e-beam: as written
    out = []
    for index, part in enumerate(parts):
        if not part.islower():
            out.append(part)                 # already capitalised, or an acronym
        elif index > 0 and part in _SMALL_WORDS:
            out.append(part)                 # Top-to-Bottom
        else:
            out.append(part[0].upper() + part[1:])
    return "-".join(out)


def title_case(heading: str) -> str:
    """*heading* in Title Case, touching only words written all in lower case.

    Commands, maths and words with a capital or a digit already in them are left
    as written; so are small words (:data:`_SMALL_WORDS`) after the first. Each
    part of a hyphenated word is capitalised, as the editors do: "Space-Charge
    Effects", "Second-Order".
    """
    masked = lb._blank(heading, [m.span() for m in lb._INLINE_MATH_RE.finditer(heading)])
    masked = lb._blank(masked, [m.span() for m in lb._KEY_ARG_RE.finditer(masked)])
    masked = lb._blank(masked, [m.span() for m in lb._COMMAND_RE.finditer(masked)])
    text = heading
    for index, match in enumerate(_HEAD_WORD_RE.finditer(masked)):
        word = match.group(0)
        new = _cased(word, first=index == 0)
        if new != word:
            text = text[:match.start()] + new + text[match.end():]
    return text


def heading_case_edits(source: str, file: str = "") -> list[Edit]:
    r"""``\subsection{Space charge effects}`` -> ``\subsection{Space Charge Effects}``.

    Third-level headings (``\subsubsection``, run into the paragraph) take
    initial capitals the same way.
    """
    text = _text_regions(source)
    edits: list[Edit] = []
    for match in _HEAD_RE.finditer(text):
        close = lb.matching_brace(text, match.end() - 1)
        if close < 0:
            continue
        start, end = match.end(), close - 1
        heading = source[start:end]
        cased = title_case(heading)
        third = match.group("level") == "subsubsection"
        edit = _edit(source, start, end, cased, check_id="BODY-HEAD-01",
                     message=("Third-level headings are written with initial capitals."
                              if third else "Subsection headings are written in Title Case."),
                     rule=("JACoW: third-level headings in Initial Caps" if third
                           else "JACoW: subsection headings in Title Case"), file=file)
        if edit:
            edits.append(edit)
    return edits


# ---------------------------------------------------------------------------
# Table captions are headings, in Title Case  (BODY-TAB-03)
# ---------------------------------------------------------------------------

#: A caption of more than one sentence is not a heading (JACoW: "if a
#: full-sentence caption is needed, sentence case with a period").
_SENTENCES_RE = re.compile(r"[.!?]\s+[A-Z]")
#: A lone lower-case letter outside maths is a symbol ("the x and y planes").
_LONE_LETTER_RE = re.compile(r"(?<![A-Za-z'\u2019\\-])[b-z](?![A-Za-z'\u2019-])")
_RUN_WORD_RE = re.compile(r"[A-Za-z'\u2019]+(?:-[A-Za-z'\u2019]+)*")
_RUN_GAP_RE = re.compile(r"[A-Za-z'\u2019 \t,;:-]*")


def title_case_runs(text: str) -> list[tuple[int, int, str]]:
    """``(start, end, replacement)`` for each run of words Title Case changes.

    A run joins the changed words that only spaces, commas and unchanged words
    separate; a number, a unit, maths or a command between them starts a new
    run. So a caption's correction never covers a unit's own fix (which would
    win the overlap and take the whole caption's correction with it), and the
    editor sees the words that change. Lone letters are symbols and are kept.
    """
    cased = title_case(text)
    for match in _LONE_LETTER_RE.finditer(text):
        cased = cased[:match.start()] + match.group(0) + cased[match.end():]
    if len(cased) != len(text):          # casing changes no length; be sure
        return []
    runs: list[list[int]] = []
    for match in _RUN_WORD_RE.finditer(text):
        start, end = match.span()
        if text[start:end] == cased[start:end]:
            continue
        if runs and _RUN_GAP_RE.fullmatch(text, runs[-1][1], start):
            runs[-1][1] = end
        else:
            runs.append([start, end])
    return [(start, end, cased[start:end]) for start, end in runs]


def table_caption_case_edits(source: str, file: str = "") -> list[Edit]:
    r"""``\caption{Main beam parameters}`` -> ``\caption{Main Beam Parameters}`` in a table.

    JACoW: a table caption is "normally a heading: initial caps of principal
    words". Measured on the author's originals against the editors' finals,
    single-sentence table captions not yet in Title Case: the editors put them
    in Title Case 232 times of 351 at IPAC'24 (66%), 32 of 44 at NAPAC'25, 11 of
    11 at HIAT'25. A caption of several sentences is left alone (2 of 50). A
    final full stop is outside the correction.
    """
    masked_source = lb.mask_comments(source)
    edits: list[Edit] = []
    for item in lb.floats(source):
        if item.env != "table":
            continue
        if _caption_move(source, masked_source, item, []):
            continue                     # moved above the table: the move recases it too
        for start, end, after in caption_case_changes(source, item):
            edit = _edit(source, start, end, after, check_id="BODY-TAB-03",
                         message="A table caption is a heading, in Title Case.",
                         rule="JACoW: table captions in Title Case (initial caps)", file=file)
            if edit:
                edits.append(edit)
    return edits


def caption_case_changes(source: str, item: lb.Float) -> list[tuple[int, int, str]]:
    """``(start, end, replacement)`` in *source* putting a table's caption in Title Case."""
    if item.env != "table" or item.caption_text is None:
        return []
    start, end = item.caption_text
    core = source[start:caption_content_end(source, start, end)].rstrip()
    core = core[:-1] if core.endswith(".") else core
    masked = lb._blank(core, [m.span() for m in lb._INLINE_MATH_RE.finditer(core)])
    if _SENTENCES_RE.search(masked) or len(re.findall(r"[A-Za-z]{2,}", masked)) < 2:
        return []
    return [(start + a, start + b, after) for a, b, after in title_case_runs(core)]


# ---------------------------------------------------------------------------
# Figure captions end with a full stop  (BODY-CAP-01)
# ---------------------------------------------------------------------------

_CAPTION_TAIL_RE = re.compile(
    r"(?:\s+|\\label\s*\{[^{}]*\}|\\vspace\*?\s*\{[^{}]*\}|\\vskip\s*-?[\d.]+\s*\w*|"
    r"\\\\|\\newline\b|\\protect\b)+$")


def caption_content_end(source: str, start: int, end: int) -> int:
    """Where a caption's sentence ends: before trailing labels and spacing."""
    text = source[start:end]
    tail = _CAPTION_TAIL_RE.search(text)
    return start + (tail.start() if tail else len(text))


def figure_caption_edits(source: str, file: str = "") -> list[Edit]:
    """A figure caption is a sentence, so it ends with a full stop.

    Proposed as an insertion right after the caption's last character, so it
    never competes with a correction to the caption's last words. Not for
    tables: a table caption is a title (editors added a full stop 0 times in 62).
    """
    edits: list[Edit] = []
    for item in lb.floats(source):
        if item.env != "figure" or item.caption_text is None:
            continue
        start, end = item.caption_text
        stop = caption_content_end(source, start, end)
        content = source[start:stop]
        if len(re.findall(r"[A-Za-z]", content)) < 3:
            continue
        if re.search(r"[.?!]\s*(?:\}|\$|\))*$", content) or re.search(r"[,;:]$", content):
            continue
        # "… (see text). \cite{x}": the sentence ended before the citation.
        if re.search(r"[.?!]\s*\\cite[a-zA-Z*]*\s*\{[^{}]*\}$", content):
            continue
        edits.append(Edit(
            check_id="BODY-CAP-01", tier=Tier.SUGGEST, confidence=Confidence.LIKELY,
            file=file, start=stop, end=stop, before="", after=".",
            message="A figure caption is a sentence and ends with a full stop.",
            rule="JACoW: figure captions end with a full stop",
        ))
    return edits


# ---------------------------------------------------------------------------
# Tables: caption above, booktabs rules  (BODY-TAB-01, BODY-TAB-02)
# ---------------------------------------------------------------------------

_HLINE_RE = re.compile(r"\\hline(?![A-Za-z@])")
_BOOKTABS_RE = re.compile(r"\\usepackage\s*(?:\[[^\]]*\]\s*)?\{[^}]*\bbooktabs\b[^}]*\}")
_MULTICOLUMN_BAR_RE = re.compile(r"\\multicolumn\s*\{[^{}]*\}\s*\{[^{}]*\|")


def booktabs_available(source: str) -> bool:
    r"""Can this paper use ``\toprule``? The JACoW class loads booktabs itself."""
    return bool(_JACOW_CLASS_RE.search(source)
                or _BOOKTABS_RE.search(lb.mask_comments(source)))


def _rule_changes(source: str, masked: str, tab: lb.Tabular) -> list[tuple[int, int, str]]:
    r"""``(start, end, replacement)`` turning a tabular's ``\hline`` into booktabs.

    A run of ``\hline`` (``\hline\hline``) is one rule: ``\toprule`` before the
    first row, ``\bottomrule`` after the last, ``\midrule`` between. Vertical
    lines leave the column specification too (booktabs rules do not meet
    them; the editors removed them in four tables of six), unless a
    ``\multicolumn`` draws its own.
    """
    if "\\begin{tabular" in masked[tab.body_start:tab.body_end]:
        return []                                   # a table inside a table: by hand
    runs: list[list[int]] = []
    for match in _HLINE_RE.finditer(masked, tab.body_start, tab.body_end):
        if runs and not masked[runs[-1][1]:match.start()].strip():
            runs[-1][1] = match.end()
        else:
            runs.append([match.start(), match.end()])
    if not runs:
        return []
    changes: list[tuple[int, int, str]] = []
    for start, end in runs:
        if not masked[tab.body_start:start].strip():
            word = "\\toprule"
        elif not masked[end:tab.body_end].strip():
            word = "\\bottomrule"
        else:
            word = "\\midrule"
        changes.append((start, end, word))
    if tab.spec and "|" in source[tab.spec[0]:tab.spec[1]] and not _MULTICOLUMN_BAR_RE.search(
            masked, tab.body_start, tab.body_end):
        spec = source[tab.spec[0]:tab.spec[1]]
        depth, kept = 0, []
        for char in spec:
            depth += char == "{"
            depth -= char == "}"
            if char != "|" or depth:
                kept.append(char)
        new_spec = "".join(kept).strip()
        if new_spec:
            changes.insert(0, (tab.spec[0], tab.spec[1], new_spec))
    return changes


def _apply(source: str, start: int, end: int, changes: list[tuple[int, int, str]]) -> str:
    """``source[start:end]`` with *changes* (absolute offsets inside it) applied."""
    out, position = [], start
    for c_start, c_end, replacement in sorted(changes):
        out.append(source[position:c_start])
        out.append(replacement)
        position = c_end
    out.append(source[position:end])
    return "".join(out)


_CENTERING_RE = re.compile(r"\s*\\centering\b\s*")
_FOLLOWING_LABEL_RE = re.compile(r"\s*\\label\s*\{[^{}]*\}")


def _caption_move(source: str, masked: str, item: lb.Float,
                  rules: list[tuple[int, int, str]]) -> Edit | None:
    """The table's caption (and its label) moved above the table, as one edit."""
    if item.caption is None or not item.tabulars:
        return None
    caption_start, caption_end = item.caption
    if caption_start < item.tabulars[0].start:
        return None                                  # already above
    if any(tab.start > caption_start for tab in item.tabulars):
        return None                                  # a table on each side of it
    label = _FOLLOWING_LABEL_RE.match(masked, caption_end)
    if label:
        caption_end = label.end()
    # The caption goes first in the float, after \centering: above any size
    # command or box, which would otherwise shrink it too.
    insert = item.inner_start
    centering = _CENTERING_RE.match(masked, insert)
    insert = centering.end() if centering else lb._skip_space(masked, insert)
    if insert >= caption_start:
        return None
    block = source[insert:caption_start]
    core = block.rstrip()
    gap = block[len(core):] or "\n"
    inside = [c for c in rules if insert <= c[0] and c[1] <= insert + len(core)]
    moved = _apply(source, insert, insert + len(core), inside)
    # The move covers the caption, so the caption's Title Case (BODY-TAB-03) goes with it.
    cased = caption_case_changes(source, item)
    after = _apply(source, caption_start, caption_end, cased) + gap + moved
    message = "A table caption goes above the table, not below it."
    if inside:
        message += (" The table's rules are also set in booktabs style (\\toprule, "
                    "\\midrule, \\bottomrule), as JACoW tables are.")
    if cased:
        message += " The caption is also put in Title Case, as a table caption is a heading."
    return _edit(source, insert, caption_end, after, check_id="BODY-TAB-01",
                 message=message, rule="JACoW: table captions above the table",
                 file="")


def table_edits(source: str, file: str = "") -> list[Edit]:
    r"""Table captions moved above their tables; ``\hline`` rules set in booktabs.

    A table that needs both gets one suggestion doing both, because the move
    covers the whole table and two edits may not overlap; the editor can
    still change its wording before accepting it.
    """
    masked = lb.mask_comments(source)
    booktabs = booktabs_available(source)
    edits: list[Edit] = []
    for item in lb.floats(source):
        if item.env != "table":
            continue
        rules: list[tuple[int, int, str]] = []
        per_tabular: list[list[tuple[int, int, str]]] = []
        if booktabs:
            for tab in item.tabulars:
                changes = _rule_changes(source, masked, tab)
                per_tabular.append(changes)
                rules.extend(changes)
        move = _caption_move(source, masked, item, rules)
        if move:
            move.file = file
            edits.append(move)
            continue
        for changes in per_tabular:
            if not changes:
                continue
            start = min(c[0] for c in changes)
            end = max(c[1] for c in changes)
            removed_bars = any(source[c[0]:c[1]].count("|") for c in changes)
            message = ("JACoW tables use booktabs rules: \\toprule above the table, "
                       "\\midrule under the header and \\bottomrule below it")
            message += ", and no vertical lines." if removed_bars else "."
            edit = _edit(source, start, end, _apply(source, start, end, changes),
                         check_id="BODY-TAB-02", message=message,
                         rule="JACoW: tables ruled with booktabs", file=file)
            if edit:
                edits.append(edit)
    return edits


def hline_tables(source: str) -> list[lb.Float]:
    r"""The tables ruled with ``\hline``, for the report."""
    masked = lb.mask_comments(source)
    return [item for item in lb.floats(source) if item.env == "table" and any(
        _HLINE_RE.search(masked, tab.body_start, tab.body_end) for tab in item.tabulars)]


# ---------------------------------------------------------------------------
# Typos: a doubled word, no space after a full stop  (BODY-TYPO-01/02)
# ---------------------------------------------------------------------------

_DOUBLED_RE = re.compile(r"(?<![\w\\])([A-Za-z]{2,})([ \t]+|[ \t]*\n[ \t]*)(\1)(?!\w)",
                         re.IGNORECASE)
#: Doubles that can be right: "that that", "had had", "is is" (rare, but real).
_GOOD_DOUBLES = frozenset({"that", "had", "is"})
_NO_SPACE_RE = re.compile(r"(?<![A-Z.\\/:@\w])([a-z]{3,})\.([A-Z][a-z]{2,})(?![\w-]*\.\w)")


def typo_edits(source: str, file: str = "") -> list[Edit]:
    """"the the" -> "the"; "chaos.The" -> "chaos. The". Running text only."""
    prose = lb.prose_mask(source)
    edits: list[Edit] = []
    for match in _DOUBLED_RE.finditer(prose):
        if match.group(1).lower() in _GOOD_DOUBLES:
            continue
        if source[match.start():match.end()] != prose[match.start():match.end()]:
            continue                                  # something was blanked in between
        edit = _edit(source, match.start(), match.end(), match.group(1),
                     check_id="BODY-TYPO-01",
                     message=f"'{match.group(1)}' is written twice.",
                     rule="Typing error: a doubled word", file=file,
                     confidence=Confidence.CERTAIN)
        if edit:
            edits.append(edit)
    for match in _NO_SPACE_RE.finditer(prose):
        if source[match.start():match.end()] != prose[match.start():match.end()]:
            continue
        edit = _edit(source, match.start(), match.end(),
                     f"{match.group(1)}. {match.group(2)}", check_id="BODY-TYPO-02",
                     message="A space is missing after the full stop.",
                     rule="Typing error: no space between two sentences", file=file)
        if edit:
            edits.append(edit)
    return edits


# ---------------------------------------------------------------------------
# Aggregate
# ---------------------------------------------------------------------------

def all_body_edits(source: str, file: str = "") -> list[Edit]:
    """Every body suggestion; :meth:`~src.edits.EditSet.build` de-overlaps them."""
    return [
        *figure_callout_edits(source, file),
        *equation_callout_edits(source, file),
        *heading_case_edits(source, file),
        *figure_caption_edits(source, file),
        *table_caption_case_edits(source, file),
        *table_edits(source, file),
        *typo_edits(source, file),
    ]


__all__ = [
    "all_body_edits", "booktabs_available", "caption_content_end",
    "equation_callout_edits", "figure_callout_edits", "figure_caption_edits",
    "caption_case_changes", "heading_case_edits", "hline_tables", "table_caption_case_edits",
    "table_edits",
    "title_case", "title_case_runs", "typo_edits",
]
