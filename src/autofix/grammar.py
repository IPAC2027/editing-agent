r"""Grammar in the body of a LaTeX paper, checked by the local model on demand.

Run per paper from the desk ("Check grammar" on the paper tab), never while
papers are prepared: the local model takes about 30 seconds a paragraph,
some 15 minutes a paper. Each paragraph of running text is sent to the model
on this computer (nothing leaves it); what comes back is kept only if it
passes :func:`acceptable`, and each kept fix is one suggestion (GRAMMAR-01)
the editor accepts, rewords or keeps as submitted. Nothing is applied.

Measured on 89 paragraphs of NAPAC2025 and HIAT2025: the model proposed 52
fixes and about 40 were real errors ("a frequent tuning tasks", "modulations
one the dispersion", "chaos.The"), 15 of them in paragraphs the editors left
alone. About three were unsafe: a change of meaning ("polarized light" became
"polarized electrons"), a "[missing word]" placeholder, a change of tense.
:func:`acceptable` is the stricter check those three called for: a fix may
change only small function words, a word's ending, a spelling two letters
away, spacing, hyphens, capitals or punctuation, and never LaTeX, maths,
numbers or brackets.

The suggestions are kept in ``aiagent_prescreen/edits_grammar.json``, beside
the paper's own ``edits.json``. They survive preparing the paper again while
the author's source is unchanged; :class:`src.desk.paper.Paper` merges them
into the paper's suggestions after checking each still fits the source.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from src.checks.spelling import distance, is_known, parse_json
from src.edits import Confidence, Edit, EditSet, Evidence, Tier, sha256
from src.parser import latex_body as lb

GRAMMAR_FILE = "edits_grammar.json"

PARA_SYSTEM = (
    "You are a careful copy editor for JACoW accelerator-physics conference papers written in "
    "LaTeX. Find only clear errors in the paragraph: misspelled words, wrong word forms "
    "(subject-verb agreement, singular or plural, tense) and missing, extra or wrong articles or "
    "prepositions that make a sentence ungrammatical. Do not rephrase for style, do not change "
    "technical terms, names, numbers, units, LaTeX commands, maths or citations, and do not "
    "change British or American spelling. If there is no clear error, return an empty list. "
    'Answer JSON: {"fixes": [{"before": "exact text copied from the paragraph, 1 to 6 words, '
    'containing the error", "after": "the same text corrected", "why": "a few words"}]}')


# ---------------------------------------------------------------------------
# Paragraphs of running text
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"\\(?:section|subsection|subsubsection|paragraph)\*?\s*(?:\[[^\]]*\]\s*)?\{")


def paragraphs(source: str, *, min_words: int = 12) -> list[tuple[int, int]]:
    """``(start, end)`` of each paragraph of running text in the body.

    Split at blank lines, around figures and tables, and at headings; a piece
    counts when at least *min_words* words of it are prose
    (:func:`~src.parser.latex_body.prose_mask`) and letters of prose are at
    least 40% of what is written (a paragraph dense with citations and inline
    maths still counts; a table or a list of commands does not).
    """
    masked = lb.mask_comments(source)
    prose = lb.prose_mask(source)
    start, end = lb.body_span(source)
    cuts = {start, end}
    for match in re.finditer(r"\n[ \t]*\n", masked[start:end]):
        cuts.update((start + match.start(), start + match.end()))
    float_spans = [(f.start, f.end) for f in lb.floats(source)]
    for a, b in float_spans:
        cuts.update((a, b))
    for match in _HEADING_RE.finditer(masked, start, end):
        close = lb.matching_brace(masked, match.end() - 1)
        cuts.update((match.start(), close if close > 0 else match.end()))
    points = sorted(c for c in cuts if start <= c <= end)
    found: list[tuple[int, int]] = []
    for a, b in zip(points, points[1:]):
        if any(fa <= a < fb for fa, fb in float_spans):
            continue
        piece = masked[a:b]
        words = prose[a:b].split()
        if len(words) < min_words:
            continue
        letters = sum(ch.isalpha() for ch in prose[a:b])
        solid = sum(not ch.isspace() for ch in piece)
        if not solid or letters / solid < 0.4:     # citations and inline maths count against
            continue
        left = len(piece) - len(piece.lstrip())
        right = len(piece.rstrip())
        found.append((a + left, a + right))
    return found


# ---------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------

#: Small words a grammar fix may swap for another of the same class. Words
#: that carry meaning of their own are deliberately absent: negations ("not",
#: "no", "never"), quantities ("all", "only", "more"), modals ("can", "must")
#: and opposites ("with"/"without", "before"/"after"), so a fix can never
#: turn a sentence round.
_WORD_CLASSES: dict[str, frozenset[str]] = {
    "article": frozenset("a an the".split()),
    "demonstrative": frozenset("this that these those such".split()),
    "preposition": frozenset("of on in at to for from by with into onto upon about via "
                             "per among between through during toward towards across "
                             "along around within".split()),
    "auxiliary": frozenset("is are was were be been being am has have had do does did".split()),
    "pronoun": frozenset("it its they them their there he she his her we our us you "
                         "your one ones".split()),
    "relative": frozenset("which who whom whose what where when whether while".split()),
}
#: Words a fix may also add or drop: the classes above, and "and".
FUNCTION_WORDS = frozenset().union(*_WORD_CLASSES.values()) | {"and"}
#: Small words that may only be corrected as a typing error ("though" for
#: "those"), never swapped or added.
_TYPO_ONLY = frozenset("or nor but so yet if because though although as than".split())


def _small_word_swap(a: str, b: str) -> bool:
    if any(a in words and b in words for words in _WORD_CLASSES.values()):
        return True
    small = FUNCTION_WORDS | _TYPO_ONLY
    return a in small and b in small and distance(a, b) <= 2

_LATEX_TOKEN_RE = re.compile(r"\\[A-Za-z]+|[$%{}~\\]|\d+(?:\.\d+)?")
_FORBIDDEN_RE = re.compile(r"[\[\]<>{}\\$%~]|\.\.\.|\u2026")
_ENDINGS = frozenset({"", "s", "es", "ed", "d", "ing", "e", "y", "ies", "ied", "al",
                      "ly", "'s", "\u2019s", "'", "\u2019", "s'", "s\u2019"})
_BRITISH_AMERICAN = re.compile(r"(our|or|ise|ize|yse|yze|isation|ization|re|er|ll|l)$")


def _bare(word: str) -> str:
    return re.sub(r"^[^\w']+|[^\w']+$", "", word)


def _same_lemma(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    common = 0
    while common < min(len(a), len(b)) and a[common] == b[common]:
        common += 1
    return common >= 3 and a[common:] in _ENDINGS and b[common:] in _ENDINGS


def _spelling_variant(a: str, b: str) -> bool:
    """British and American spellings of one word ("colour"/"color")."""
    stem_a = _BRITISH_AMERICAN.sub("", a.lower())
    stem_b = _BRITISH_AMERICAN.sub("", b.lower())
    return stem_a == stem_b and a.lower() != b.lower()


def _word_pair_ok(a: str, b: str) -> bool:
    """May the word *a* become *b* in a grammar fix?"""
    if a == b:
        return True
    if a.lower() == b.lower():
        return True                                  # a capital
    bare_a, bare_b = _bare(a), _bare(b)
    if bare_a == bare_b or bare_a.lower() == bare_b.lower():
        return True                                  # punctuation around it
    la, lb_ = bare_a.lower(), bare_b.lower()
    if not la or not lb_:
        return False
    if _small_word_swap(la, lb_):
        return True
    if _spelling_variant(la, lb_):
        return False
    if _same_lemma(la, lb_):
        return True                                  # task/tasks, depends/depend
    if not is_known(la) and len(la) >= 3 and distance(la, lb_) <= 2:
        return True                                  # quarupole -> quadrupole
    return False


def acceptable(paragraph: str, before: str, after: str) -> bool:
    """Does a proposed fix stay inside what a grammar check may change?

    *before* must sit exactly once in *paragraph*; LaTeX, maths, numbers and
    brackets must not change; at most eight words, at most three added or
    removed. Word by word, a change must be a function word added, dropped or
    swapped, a word's ending, a misspelling two letters away, a capital,
    punctuation, or words joined or split ("gapfor" -> "gap for",
    "photo- cathodes" -> "photocathodes"). A doubled word may lose its twin.
    """
    if not before or not after or before == after:
        return False
    if len(re.findall(_loose(before), paragraph)) != 1:
        return False
    if _FORBIDDEN_RE.search(after) or _FORBIDDEN_RE.search(before):
        return False
    if _LATEX_TOKEN_RE.findall(before) != _LATEX_TOKEN_RE.findall(after):
        return False
    words_b, words_a = before.split(), after.split()
    if len(words_b) > 8 or abs(len(words_a) - len(words_b)) > 3:
        return False

    lower_b = [_bare(w).lower() for w in words_b]
    lower_a = [_bare(w).lower() for w in words_a]
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, lower_b, lower_a, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        old, new = words_b[i1:i2], words_a[j1:j2]
        joined_old = re.sub(r"[\s\-]", "", "".join(old)).lower()
        joined_new = re.sub(r"[\s\-]", "", "".join(new)).lower()
        if old and new and _bare(joined_old) == _bare(joined_new):
            continue                                 # spacing and hyphens only
        if tag == "delete" and all(
                _bare(w).lower() in FUNCTION_WORDS
                or (i1 > 0 and _bare(w).lower() == lower_b[i1 - 1]) for w in old):
            continue                                 # an extra small word, or a twin
        if tag == "insert" and all(_bare(w).lower() in FUNCTION_WORDS for w in new):
            continue
        if tag == "replace":
            content_old = [w for w in old if _bare(w).lower() not in FUNCTION_WORDS]
            content_new = [w for w in new if _bare(w).lower() not in FUNCTION_WORDS]
            if len(old) == len(new) and all(_word_pair_ok(a, b) for a, b in zip(old, new)):
                continue
            if len(content_old) == len(content_new) and all(
                    _word_pair_ok(a, b) for a, b in zip(content_old, content_new)):
                continue
        return False
    return True


def _loose(text: str) -> str:
    """A pattern for *text* as whole words, any run of white space standing for any other.

    Whole words: "as overlay" must not be found inside "has overlay".
    """
    pattern = r"\s+".join(re.escape(token) for token in text.split())
    if text[:1].isalnum():
        pattern = r"(?<![\w])" + pattern
    if text[-1:].isalnum():
        pattern += r"(?![\w])"
    return pattern


# ---------------------------------------------------------------------------
# Asking the model, paragraph by paragraph
# ---------------------------------------------------------------------------

def ask_model(paragraph: str) -> list[dict]:
    """The local model's fixes for one paragraph (raises if it is not reachable)."""
    from src.llm import client

    answer = parse_json(client.chat(PARA_SYSTEM, paragraph, json_mode=True, temperature=0.0))
    fixes = answer.get("fixes")
    return [f for f in fixes if isinstance(f, dict)] if isinstance(fixes, list) else []


def _edit_id(before: str, after: str, context_before: str, context_after: str) -> str:
    """The same fix in the same place keeps its id when the check runs again."""
    digest = hashlib.sha1(
        f"{context_before}\x00{before}\x00{after}\x00{context_after}".encode("utf-8"))
    return "G" + digest.hexdigest()[:6]


def grammar_edits(source: str, *, file: str = "", taken: list[tuple[int, int]] | None = None,
                  ask: Callable[[str], list[dict]] | None = None,
                  progress: Callable[[int, int], None] | None = None,
                  model: str = "") -> tuple[list[Edit], dict]:
    """GRAMMAR-01 suggestions for the paper, and a summary of the run.

    *taken* are spans other edits already own; a fix overlapping one is
    dropped (the paper's own suggestions come first). *progress(done, total)*
    is called after each paragraph.
    """
    ask = ask or ask_model
    prose = lb.prose_mask(source)
    comments_masked = lb.mask_comments(source)
    claimed = list(taken or [])
    spans = paragraphs(source)
    edits: list[Edit] = []
    summary = {"paragraphs": len(spans), "proposed": 0, "kept": 0, "errors": 0}
    started = time.monotonic()
    for index, (start, end) in enumerate(spans):
        masked = comments_masked[start:end]
        text = " ".join(masked.split())
        try:
            fixes = ask(text)
        except Exception:  # noqa: BLE001 — counted, and the run goes on
            summary["errors"] += 1
            if summary["errors"] >= 2 and summary["errors"] == index + 1:
                raise                     # nothing has worked yet: the model is not there
            fixes = []
        summary["proposed"] += len(fixes)
        for fix in fixes:
            before = str(fix.get("before", "")).strip()
            after = str(fix.get("after", "")).strip()
            if not acceptable(text, before, after):
                continue
            hits = list(re.finditer(_loose(before), masked))
            if len(hits) != 1:
                continue
            a, b = start + hits[0].start(), start + hits[0].end()
            if prose[a:b] != source[a:b]:
                continue                                  # touches maths or a command
            if any(a < cb and ca < b for ca, cb in claimed):
                continue
            claimed.append((a, b))
            context_before = source[max(0, a - 40):a]
            context_after = source[b:b + 40]
            why = str(fix.get("why", "")).strip()[:160]
            edits.append(Edit(
                id=_edit_id(source[a:b], after, context_before, context_after),
                check_id="GRAMMAR-01", tier=Tier.SUGGEST, confidence=Confidence.UNCERTAIN,
                file=file, start=a, end=b, before=source[a:b], after=after,
                message=("The local model suggests this" + (f": {why}." if why else ".")),
                rule="Grammar, judged by the local model",
                evidence=Evidence(source="llm", detail=model or "local model"),
                line=source.count("\n", 0, a) + 1,
                context_before=context_before, context_after=context_after,
            ))
        if progress:
            progress(index + 1, len(spans))
    if spans and summary["errors"] == len(spans):
        # Not one answer: say so, rather than record "checked, nothing found"
        # over whatever an earlier check found.
        raise RuntimeError("the local model did not answer for any paragraph")
    summary["kept"] = len(edits)
    summary["seconds"] = round(time.monotonic() - started)
    edits.sort(key=lambda e: (e.start, e.end))
    return edits, summary


def write(out_dir: Path, source: str, file: str, edits: list[Edit], summary: dict,
          model: str = "") -> Path:
    """``edits_grammar.json``: the suggestions, the source they fit, and the run."""
    payload = EditSet(file=file, source_sha256=sha256(source), edits=edits).model_dump(mode="json")
    payload.update({
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": model, **summary,
    })
    path = out_dir / GRAMMAR_FILE
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


def read(out_dir: Path) -> dict:
    try:
        data = json.loads((out_dir / GRAMMAR_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


__all__ = ["GRAMMAR_FILE", "PARA_SYSTEM", "acceptable", "grammar_edits", "paragraphs",
           "read", "write"]
