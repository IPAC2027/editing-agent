r"""Where things are in the body of a LaTeX paper: floats, captions, tables, prose.

Shared by the body rules (:mod:`src.autofix.latex_body_edits`), the report-only
float checks (:mod:`src.checks.float_checks`), the spelling check
(:mod:`src.checks.spelling`) and the on-demand grammar check
(:mod:`src.autofix.grammar`). Everything is a character offset into the
unmodified source, so whatever is built on it can become a span edit.

Two masks do most of the work, and both keep every offset where it was:

* :func:`mask_comments` blanks ``% …`` comments, so a commented-out table or
  ``\bibliography`` is never mistaken for a real one;
* :func:`prose_mask` blanks everything that is not running text (maths,
  commands, labels and citations, tables, the title and authors, the reference
  list), so a rule about words only ever sees words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Masks
# ---------------------------------------------------------------------------

_COMMENT_RE = re.compile(r"(?<!\\)%[^\n]*")


def _blank(text: str, spans) -> str:
    """*text* with each ``(start, end)`` in *spans* replaced by spaces, newlines kept."""
    chars = list(text)
    for start, end in spans:
        for index in range(max(0, start), min(len(chars), end)):
            if chars[index] != "\n":
                chars[index] = " "
    return "".join(chars)


def mask_comments(source: str) -> str:
    """*source* with every comment blanked, offsets unchanged."""
    return _blank(source, (m.span() for m in _COMMENT_RE.finditer(source)))


def matching_brace(text: str, open_index: int) -> int:
    r"""Index just past the ``}`` that closes the ``{`` at *open_index*; -1 if none.

    Escaped braces (``\{``) do not count. Run it on :func:`mask_comments`
    output, so a brace in a comment does not count either.
    """
    if open_index >= len(text) or text[open_index] != "{":
        return -1
    depth = 0
    index = open_index
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return -1


def _skip_space(text: str, index: int) -> int:
    while index < len(text) and text[index] in " \t\n":
        index += 1
    return index


def _optional_arg(text: str, index: int) -> int:
    """Past a ``[...]`` starting at *index* (after spaces), or *index* if none."""
    at = _skip_space(text, index)
    if at < len(text) and text[at] == "[":
        close = text.find("]", at)
        if close >= 0:
            return close + 1
    return index


def body_span(source: str) -> tuple[int, int]:
    r"""From ``\begin{document}`` to the reference list (or ``\end{document}``)."""
    masked = mask_comments(source)
    begin = masked.find("\\begin{document}")
    start = begin + len("\\begin{document}") if begin >= 0 else 0
    end = len(source)
    for marker in ("\\begin{thebibliography}", "\\printbibliography",
                   "\\bibliography{", "\\end{document}"):
        cut = masked.find(marker, start)
        if cut >= 0:
            end = min(end, cut)
    return start, end


def command_arg_span(source: str, command: str) -> tuple[int, int] | None:
    r"""Span of the first ``\command{...}``, the command included; None if absent."""
    masked = mask_comments(source)
    match = re.search(r"\\" + command + r"\*?\s*(?:\[[^\]]*\]\s*)?\{", masked)
    if not match:
        return None
    close = matching_brace(masked, match.end() - 1)
    return (match.start(), close) if close > 0 else None


#: Arguments that hold no prose: keys, file names, addresses, lengths. Only the
#: first argument: the second of ``\href{url}{text}`` or ``\textcolor{red}{text}``
#: is what the reader sees.
_KEY_ARG_RE = re.compile(
    r"\\(?:label|ref|eqref|cref|Cref|autoref|vref|pageref|subref|nameref|"
    r"cite[a-zA-Z*]*|includegraphics|input|include|bibliography|addbibresource|"
    r"url|href|nolinkurl|path|verb|hyperref|begin|end|"
    r"vspace|hspace|vskip|hskip|color|textcolor|colorbox)\*?"
    r"\s*(?:\[[^\]]*\]\s*)?(?:\{[^{}]*\})?"
)
#: Commands every argument of which is not prose: quantities and definitions.
_ALL_ARGS_RE = re.compile(
    r"\\(?:SI|si|qty|unit|num|ang|SIrange|qtyrange|numrange|setlength|addtolength|"
    r"newcommand|renewcommand|providecommand|definecolor|documentclass|usepackage)\*?"
    r"\s*(?:\[[^\]]*\]\s*)?(?:\{(?:[^{}]|\{[^{}]*\})*\}\s*){0,3}"
)
_INLINE_MATH_RE = re.compile(r"(?<!\\)\$\$.*?(?<!\\)\$\$|(?<!\\)\$(?:\\.|[^$\\])*\$|"
                             r"\\\(.*?\\\)|\\\[.*?\\\]", re.DOTALL)
_NON_PROSE_ENV_RE = re.compile(
    r"\\begin\{(equation\*?|align\*?|alignat\*?|eqnarray\*?|gather\*?|multline\*?|"
    r"flalign\*?|math|displaymath|split|verbatim|Verbatim|lstlisting|minted|"
    r"tabular\*?|tabularx|longtable|array|tikzpicture|thebibliography)\}"
    r".*?\\end\{\1\}",
    re.DOTALL,
)
_COMMAND_RE = re.compile(r"\\(?:[A-Za-z@]+\*?|.)")


def prose_mask(source: str) -> str:
    """*source* with everything but running text in the body blanked.

    What survives is the words an author wrote: outside the body, maths,
    tables, comments, labels and citations, file names, addresses, the title
    and author block, and every command name are blanked. Braces and the text
    inside formatting commands (``\\textbf{...}``) are kept, so a word inside
    them is still a word.
    """
    start, end = body_span(source)
    text = mask_comments(source)
    spans: list[tuple[int, int]] = [(0, start), (end, len(source))]
    for command in ("title", "author", "affiliation", "thanks", "email", "orcid"):
        for match in re.finditer(r"\\" + command + r"\*?\s*(?:\[[^\]]*\]\s*)?\{", text):
            close = matching_brace(text, match.end() - 1)
            if close > 0:
                spans.append((match.start(), close))
    spans += [m.span() for m in _NON_PROSE_ENV_RE.finditer(text)]
    spans += [m.span() for m in _INLINE_MATH_RE.finditer(text)]
    text = _blank(text, spans)
    text = _blank(text, (m.span() for m in _ALL_ARGS_RE.finditer(text)))
    text = _blank(text, (m.span() for m in _KEY_ARG_RE.finditer(text)))
    return _blank(text, (m.span() for m in _COMMAND_RE.finditer(text)))


def author_mask(source: str) -> str:
    r"""*source* with everything blanked but the words of the author block.

    The names and affiliations of ``\author{…}`` (and ``\affiliation``,
    ``\affil``, ``\address``), wherever they are; footnotes, e-mail addresses,
    ORCIDs and commands blanked. An affiliation is where "Michgan State
    University" hides, and it is not running text.
    """
    text = mask_comments(source)
    keep: list[tuple[int, int]] = []
    for command in ("author", "affiliation", "affil", "address"):
        for match in re.finditer(r"\\" + command + r"\*?\s*(?:\[[^\]]*\]\s*)?\{", text):
            close = matching_brace(text, match.end() - 1)
            if close > 0:
                keep.append((match.end(), close - 1))
    keep.sort()
    blank: list[tuple[int, int]] = []
    position = 0
    for start, end in keep:
        if start > position:
            blank.append((position, start))
        position = max(position, end)
    blank.append((position, len(text)))
    text = _blank(text, blank)
    for command in ("thanks", "email", "orcid", "footnote"):
        for match in re.finditer(r"\\" + command + r"\*?\s*\{", text):
            close = matching_brace(text, match.end() - 1)
            if close > 0:
                text = _blank(text, [(match.start(), close)])
    text = _blank(text, (m.span() for m in re.finditer(r"\S+@\S+", text)))
    text = _blank(text, (m.span() for m in _KEY_ARG_RE.finditer(text)))
    return _blank(text, (m.span() for m in _COMMAND_RE.finditer(text)))


# ---------------------------------------------------------------------------
# Floats
# ---------------------------------------------------------------------------

@dataclass
class Tabular:
    """One ``tabular``/``tabular*``/``tabularx`` environment."""

    env: str
    start: int                       # at \begin
    end: int                         # just past \end{...}
    spec: tuple[int, int] | None     # the column specification, inside its braces
    body_start: int                  # after the specification
    body_end: int                    # at \end{...}


@dataclass
class Float:
    """One ``figure`` or ``table`` environment (starred or not)."""

    env: str                          # "figure" | "table"
    star: bool
    start: int                        # at \begin
    end: int                          # just past \end{...}
    inner_start: int                  # after \begin{env}[placement]
    inner_end: int                    # at \end{env}
    caption: tuple[int, int] | None = None        # \caption...{...}, whole command
    caption_text: tuple[int, int] | None = None   # inside the caption's braces
    labels: list[tuple[str, int]] = field(default_factory=list)
    graphics: list[tuple[str, str, int]] = field(default_factory=list)  # (options, file, at)
    tabulars: list[Tabular] = field(default_factory=list)


def matching_end(text: str, env: str, after: int) -> tuple[int, int] | None:
    r"""``(start, end)`` of the ``\end{env}`` closing a ``\begin{env}`` before *after*.

    Counts nested environments of the same name. Run it on masked text.
    """
    pattern = re.compile(r"\\(begin|end)\{" + re.escape(env) + r"\}")
    depth = 1
    for match in pattern.finditer(text, after):
        depth += 1 if match.group(1) == "begin" else -1
        if depth == 0:
            return match.span()
    return None


_FLOAT_RE = re.compile(r"\\begin\{(figure|table)(\*?)\}")
_SUB_ENV_RE = re.compile(r"\\begin\{(subfigure|subtable|minipage|subfloat|wrapfigure)\}")
_CAPTION_RE = re.compile(r"\\caption(?![A-Za-z@])\*?\s*(?:\[[^\]]*\]\s*)?\{")
_LABEL_RE = re.compile(r"\\label\s*\{([^{}]+)\}")
_GRAPHICS_RE = re.compile(r"\\includegraphics\*?\s*(\[[^\]]*\])?\s*\{([^{}]+)\}")
_TABULAR_RE = re.compile(r"\\begin\{(tabular\*?|tabularx)\}")


def _tabulars(masked: str, start: int, end: int) -> list[Tabular]:
    found: list[Tabular] = []
    position = start
    while True:
        match = _TABULAR_RE.search(masked, position, end)
        if not match:
            return found
        env = match.group(1)
        closing = matching_end(masked, env, match.end())
        if closing is None or closing[1] > end:
            return found
        at = _optional_arg(masked, match.end())
        if env in ("tabular*", "tabularx"):          # the width comes first
            at = _skip_space(masked, at)
            if at < len(masked) and masked[at] == "{":
                at = matching_brace(masked, at)
        at = _skip_space(masked, at) if at > 0 else -1
        spec = None
        body_start = match.end()
        if at > 0 and masked[at] == "{":
            close = matching_brace(masked, at)
            if close > 0:
                spec, body_start = (at + 1, close - 1), close
        found.append(Tabular(env=env, start=match.start(), end=closing[1], spec=spec,
                             body_start=body_start, body_end=closing[0]))
        position = closing[1]


def floats(source: str) -> list[Float]:
    """Every figure and table in the body, in source order."""
    masked = mask_comments(source)
    body_start, body_end = body_span(source)
    out: list[Float] = []
    position = body_start
    while True:
        match = _FLOAT_RE.search(masked, position, body_end)
        if not match:
            return out
        env, star = match.group(1), match.group(2)
        closing = matching_end(masked, env + star, match.end())
        if closing is None:
            return out
        inner_start = _optional_arg(masked, match.end())
        item = Float(env=env, star=bool(star), start=match.start(), end=closing[1],
                     inner_start=inner_start, inner_end=closing[0])
        # Captions of subfigures and minipages are not the float's own.
        nested: list[tuple[int, int]] = []
        for sub in _SUB_ENV_RE.finditer(masked, inner_start, closing[0]):
            sub_end = matching_end(masked, sub.group(1), sub.end())
            if sub_end:
                nested.append((sub.start(), sub_end[1]))
        for caption in _CAPTION_RE.finditer(masked, inner_start, closing[0]):
            if any(a <= caption.start() < b for a, b in nested):
                continue
            close = matching_brace(masked, caption.end() - 1)
            if close > 0:
                item.caption = (caption.start(), close)
                item.caption_text = (caption.end(), close - 1)
            break
        item.labels = [(m.group(1).strip(), m.start())
                       for m in _LABEL_RE.finditer(masked, inner_start, closing[0])]
        item.graphics = [((m.group(1) or "").strip("[]"), m.group(2).strip(), m.start())
                         for m in _GRAPHICS_RE.finditer(masked, inner_start, closing[0])]
        item.tabulars = _tabulars(masked, inner_start, closing[0])
        out.append(item)
        position = closing[1]


def line_of(source: str, position: int) -> int:
    return source.count("\n", 0, position) + 1


__all__ = [
    "Float", "Tabular", "body_span", "command_arg_span", "floats", "line_of",
    "mask_comments", "matching_brace", "matching_end", "prose_mask",
]
