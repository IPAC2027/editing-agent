r"""Report-only checks on a LaTeX paper's figures and tables.

- FLOAT-REF-01    a figure or table the text never refers to (tag TC08)
- FIG-NAME-01     figure files not named after the paper (``MOP001_f1.png``)
- TABLE-RULES-01  tables ruled with ``\hline`` rather than booktabs

Findings, not edits: referring to a figure means writing a sentence, and a
figure file is renamed on disk, not in a span of the source. The booktabs
rules *are* also offered as a suggestion, table by table
(:func:`src.autofix.latex_body_edits.table_edits`); this is the paper-level
report of them. Measured on NAPAC2025 and HIAT2025: editors changed the text
for 24% of never-referenced floats (and tagged TC08 on 28 papers), and renamed
61% of figure files not named after the paper.
"""

from __future__ import annotations

import re

from src.autofix.latex_body_edits import booktabs_available, hline_tables
from src.models import Finding, Severity
from src.parser import latex_body as lb

_REF_RE = re.compile(r"\\(?:ref|autoref|cref|Cref|vref|subref|nameref|pageref)\*?\s*\{([^{}]+)\}"
                     r"|\\hyperref\s*\[([^\]]+)\]")
_NUMBER_LIST = r"(\d+(?:\s*(?:,|and|&|to|-{1,3}|\u2013)\s*\d+)*)"
_LITERAL = {
    "figure": re.compile(r"\b(?:Figs?\.|Figures?|FIGS?\.)(?:~|\s|\\,)*" + _NUMBER_LIST),
    "table": re.compile(r"\b(?:Tables?|TABLES?|Tabs?\.)(?:~|\s|\\,)*" + _NUMBER_LIST),
}


def _numbers(listed: str) -> set[int]:
    """``"2, 3 and 5-7"`` -> ``{2, 3, 5, 6, 7}``."""
    found: set[int] = set()
    for part in re.split(r"\s*(?:,|and|&)\s*", listed):
        bounds = re.split(r"\s*(?:to|-{1,3}|\u2013)\s*", part)
        if len(bounds) == 2 and bounds[0].isdigit() and bounds[1].isdigit():
            low, high = int(bounds[0]), int(bounds[1])
            if 0 < high - low < 30:
                found.update(range(low, high + 1))
                continue
        found.update(int(b) for b in bounds if b.isdigit())
    return found


def unreferenced_floats(source: str) -> list[Finding]:
    r"""FLOAT-REF-01: figures and tables the text never refers to.

    Referred to means: a ``\ref`` (or ``\autoref``, ``\cref``, …) to one of its
    labels outside the float itself, or its number written out ("Fig. 3",
    "Tables 1 and 2"), which is how a float without a label is usually cited.
    Numbers are counted in source order, as LaTeX numbers floats.
    """
    masked = lb.mask_comments(source)
    start, end = lb.body_span(source)
    items = lb.floats(source)
    refs: list[tuple[str, int]] = []
    for match in _REF_RE.finditer(masked, start, end):
        for label in (match.group(1) or match.group(2) or "").split(","):
            refs.append((label.strip(), match.start()))
    findings: list[Finding] = []
    counters = {"figure": 0, "table": 0}
    for item in items:
        if item.caption is None:
            continue                       # no caption, no number
        counters[item.env] += 1
        number = counters[item.env]
        labels = {label for label, _ in item.labels}
        if any(label in labels and not (item.start <= at < item.end) for label, at in refs):
            continue
        outside = masked[start:item.start] + " " + masked[item.end:end]
        if any(number in _numbers(m.group(1)) for m in _LITERAL[item.env].finditer(outside)):
            continue
        name = "Figure" if item.env == "figure" else "Table"
        label_note = f" (\\label{{{sorted(labels)[0]}}})" if labels else " (it has no \\label)"
        caption = " ".join(source[item.caption_text[0]:item.caption_text[1]].split()) \
            if item.caption_text else ""
        findings.append(Finding(
            check_id="FLOAT-REF-01",
            severity=Severity.WARNING,
            line=lb.line_of(source, item.caption[0]),
            original=caption[:120],
            message=(f"{name} {number}{label_note} is never referred to in the text. "
                     "Every figure and table is cited in the text, in order."),
        ))
    return findings


def figure_file_names(source: str, paper_id: str) -> list[Finding]:
    """FIG-NAME-01: figure files not named after the paper, e.g. ``MOP001_f1.png``.

    One finding per paper, listing the files. Only for a JACoW paper code;
    a paper whose code is not known (a folder called "main") says nothing.
    """
    if not re.fullmatch(r"[A-Z]{2,8}\d{1,4}[A-Z]?", paper_id or ""):
        return []
    wrong: list[str] = []
    first_line = None
    for item in lb.floats(source):
        for _options, path, at in item.graphics:
            base = path.replace("\\", "/").split("/")[-1]
            if not base.upper().startswith(paper_id.upper()) and base not in wrong:
                wrong.append(base)
                first_line = first_line or lb.line_of(source, at)
    if not wrong:
        return []
    shown = ", ".join(wrong[:6]) + (f", … ({len(wrong)} in all)" if len(wrong) > 6 else "")
    return [Finding(
        check_id="FIG-NAME-01",
        severity=Severity.INFO,
        line=first_line,
        original=wrong[0],
        message=(f"Figure files are named after the paper ({paper_id}_f1.png, "
                 f"{paper_id}_f2.pdf, …); {len(wrong)} are not: {shown}. Rename the "
                 "files and the \\includegraphics lines together."),
    )]


def table_rules(source: str) -> list[Finding]:
    r"""TABLE-RULES-01: the paper's tables ruled with ``\hline``, reported once."""
    tables = hline_tables(source)
    if not tables:
        return []
    count = len(tables)
    which = "table is" if count == 1 else "tables are"
    if booktabs_available(source):
        how = ("A booktabs version of each is offered as a suggestion in the source.")
    else:
        how = ("The paper does not load booktabs (\\usepackage{booktabs}), so no "
               "suggestion was made.")
    return [Finding(
        check_id="TABLE-RULES-01",
        severity=Severity.INFO,
        line=lb.line_of(source, tables[0].start),
        message=(f"{count} {which} ruled with \\hline. JACoW tables use the booktabs "
                 f"rules \\toprule, \\midrule and \\bottomrule, without vertical lines. "
                 + how),
    )]


def run_all(source: str, paper_id: str) -> list[Finding]:
    return [*unreferenced_floats(source), *figure_file_names(source, paper_id),
            *table_rules(source)]


__all__ = ["figure_file_names", "run_all", "table_rules", "unreferenced_floats"]
