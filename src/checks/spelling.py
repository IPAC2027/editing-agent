r"""Spelling in the body of a LaTeX paper: a word list finds candidates, the local model judges them.

A word list alone is useless on these papers: it flags about eight words per
paper, almost all of them names, software and technical terms. So the list only
*finds* candidates, and the local model decides which are misspellings and of
what. Measured on NAPAC2025 and HIAT2025 (171 flagged words): the model called
9 misspelled, 8 with the very correction the editors made and the ninth a real
typo they missed ("intenisty"); it called no correct word misspelled. About
six seconds a word, under a minute a paper.

The word lists ship with the tool, so every computer flags the same words:

``src/assets/words/english.txt.gz``
    Webster's Second International (1934, public domain: the macOS and BSD
    ``/usr/share/dict/web2``), words of four letters or more, lower case.
``src/assets/words/accelerator.txt``
    Words in at least two papers of the pulled conferences that the English
    list lacks ("sextupoles", "linac", "undulator"). Rebuild it with::

        uv run python -m src.checks.spelling build NAPAC2025 HIAT2025

What the model may do is narrow: say whether one word is misspelled, and offer
a word at most two letters away that is itself in the lists. Each answer
becomes a suggestion (SPELL-01) the editor accepts or keeps; nothing is applied.

LaTeX papers: :func:`spelling_edits` (span edits on the source). Word papers:
:func:`word_spelling_fixes` (spans on paragraphs, written as tracked changes).
Both find words with :func:`_collect` and judge them with :func:`_judge`.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
import sys
from collections.abc import Callable
from functools import lru_cache
from typing import Any
from pathlib import Path

from src.edits import Confidence, Edit, Evidence, Tier
from src.models import Finding, Severity
from src.parser import latex_body as lb

log = logging.getLogger(__name__)

WORDS_DIR = Path(__file__).resolve().parent.parent / "assets" / "words"
ENGLISH = WORDS_DIR / "english.txt.gz"
ACCELERATOR = WORDS_DIR / "accelerator.txt"

#: At most this many words are put to the model per paper (about four minutes).
WORD_LIMIT = 40

#: A word: a capital or small letter, then small letters only. Acronyms,
#: CamelCase and words joined by hyphens are never candidates.
_WORD_RE = re.compile(r"(?<![\w\\-])[A-Za-z][a-z]+(?![\w-])")
_SUFFIX_RE = re.compile(r"(s|es|ed|ing|ly|er|ers|al|ally)$")
#: Initials just before a word of the author block: the word is a surname.
_AFTER_INITIALS_RE = re.compile(r"(?<![A-Za-z])[A-Z]\.(?:[\s~-]*[A-Z]\.)*[\s~]*\Z")


@lru_cache(maxsize=1)
def known_words() -> frozenset[str]:
    """Both word lists, lower case."""
    words: set[str] = set()
    try:
        with gzip.open(ENGLISH, "rt", encoding="utf-8") as handle:
            words.update(line.strip() for line in handle if line.strip())
    except OSError:
        log.warning("the English word list %s could not be read", ENGLISH)
    try:
        words.update(line.strip().lower() for line in
                     ACCELERATOR.read_text(encoding="utf-8").splitlines()
                     if line.strip() and not line.startswith("#"))
    except OSError:
        log.warning("the accelerator word list %s could not be read", ACCELERATOR)
    return frozenset(words)


def is_known(word: str) -> bool:
    lower = word.lower()
    words = known_words()
    return lower in words or _SUFFIX_RE.sub("", lower) in words


def distance(a: str, b: str) -> int:
    """Levenshtein distance."""
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (char_a != char_b)))
        previous = current
    return previous[-1]


def _collect(texts) -> list[tuple[str, list[tuple]]]:
    """``(word, [(key, position)])`` for each unknown word, in order of first use.

    *texts* are ``(key, text to search, text around it, is the author block)``;
    the third is where a surname's initials are looked for ("A. B. Surname" is
    a name, not a word). Words of four letters or more; positions are every
    place the word is written, whatever its capital.
    """
    found: dict[str, list[tuple]] = {}
    known: set[str] = set()
    for key, text, around, authors in texts:
        for match in _WORD_RE.finditer(text):
            lower = match.group(0).lower()
            if len(lower) < 4 or lower in known:
                continue
            if authors and _AFTER_INITIALS_RE.search(
                    around[max(0, match.start() - 40):match.start()]):
                continue
            if lower not in found:
                if is_known(lower):
                    known.add(lower)
                    continue
                found[lower] = []
            if (key, match.start()) not in found[lower]:
                found[lower].append((key, match.start()))
    return list(found.items())


def candidates(source: str) -> list[tuple[str, list[int]]]:
    """``(word, [positions])`` for each unknown word of a LaTeX source: the
    body's first, in order of first use, then the author block's.

    Running text (:func:`src.parser.latex_body.prose_mask`) and the names and
    affiliations (:func:`~src.parser.latex_body.author_mask`). The body comes
    first so that a long author list cannot use up :data:`WORD_LIMIT`.
    """
    found = _collect([(None, lb.prose_mask(source), source, False),
                      (None, lb.author_mask(source), source, True)])
    return [(word, [position for _key, position in places]) for word, places in found]


def context(source: str, position: int, width: int = 160) -> str:
    masked = lb.mask_comments(source)
    return " ".join(masked[max(0, position - width):position + width].split())


# ---------------------------------------------------------------------------
# Asking the model
# ---------------------------------------------------------------------------

WORD_SYSTEM = (
    "You check single words that a spell checker flagged in accelerator-physics conference "
    "papers. Most flags are not errors: surnames, place names, software, chemicals, acronyms, "
    "technical terms and correct words a small dictionary lacks. Say a word is misspelled only "
    "when it is clearly a misspelling of an ordinary English or technical word, and give that "
    'word. Answer JSON: {"misspelled": true or false, "correction": "the word, or empty"}')


def parse_json(raw: str) -> dict:
    """The JSON object in a model's answer; ``{}`` when there is none."""
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return {}
        try:
            data = json.loads(match.group(0))
        except ValueError:
            return {}
    return data if isinstance(data, dict) else {}


def ask_model(word: str, where: str) -> dict:
    """The local model's verdict on one word (raises if the model is not reachable)."""
    from src.llm import client

    return parse_json(client.chat(WORD_SYSTEM, f"Word: {word}\nWhere it appears: ...{where}...",
                                  json_mode=True, temperature=0.0))


def correction(word: str, answer: dict) -> str:
    """The model's correction if it passes the guard, else ``""``.

    The guard: the model said misspelled; the correction is one plain word, at
    most two letters from the original, and itself in the word lists.
    """
    if not answer.get("misspelled"):
        return ""
    fixed = str(answer.get("correction") or "").strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z'’-]*", fixed):
        return ""
    if fixed.lower() == word.lower() or distance(fixed.lower(), word.lower()) > 2:
        return ""
    if not is_known(fixed):
        return ""
    return fixed.lower()


def _cased_like(model: str, written: str) -> str:
    if written[:1].isupper():
        return model[:1].upper() + model[1:]
    return model


def _judge(found: list[tuple[str, list]], where: Callable[[Any], str],
           ask: Callable[[str, str], dict], limit: int):
    """``(corrections {word: fixed}, findings)`` for the first *limit* words.

    If the model fails, no further words are asked and a finding says spelling
    was not checked, so a model that went away halfway costs one timeout, not
    forty.
    """
    fixed_words: dict[str, str] = {}
    findings: list[Finding] = []
    for word, places in found[:limit]:
        try:
            answer = ask(word, where(places[0]))
        except Exception as exc:  # noqa: BLE001 — any failure means "not checked"
            log.warning("spelling: the model did not answer (%s)", exc)
            findings.append(Finding(
                check_id="SPELL-00", severity=Severity.INFO,
                message=("Spelling was not checked: the local model did not answer "
                         f"({type(exc).__name__}). Prepare the paper again once it is "
                         "running.")))
            return fixed_words, findings
        fixed = correction(word, answer)
        if fixed:
            fixed_words[word] = fixed
    if len(found) > limit:
        findings.append(Finding(
            check_id="SPELL-00", severity=Severity.INFO,
            message=(f"Spelling was checked for the first {limit} of {len(found)} words "
                     "the word lists do not know; the rest were not put to the model.")))
    return fixed_words, findings


def _message(written: str, after: str) -> str:
    return f"'{written}' looks misspelled; the local model suggests '{after}'."


def spelling_edits(source: str, *, file: str = "",
                   ask: Callable[[str, str], dict] | None = None,
                   limit: int = WORD_LIMIT, model: str = "") -> tuple[list[Edit], list[Finding]]:
    """SPELL-01 suggestions for the words the model judged misspelled.

    *ask* is ``ask(word, context) -> {"misspelled", "correction"}``; by default
    the local model.
    """
    found = candidates(source)
    fixed_words, findings = _judge([(w, list(p)) for w, p in found],
                                   lambda position: context(source, position),
                                   ask or ask_model, limit)
    edits: list[Edit] = []
    for word, positions in found:
        fixed = fixed_words.get(word)
        if not fixed:
            continue
        for position in positions:
            written = source[position:position + len(word)]
            after = _cased_like(fixed, written)
            if written == after:
                continue
            edits.append(Edit(
                check_id="SPELL-01", tier=Tier.SUGGEST, confidence=Confidence.UNCERTAIN,
                file=file, start=position, end=position + len(word), before=written,
                after=after, message=_message(written, after),
                rule="Spelling, judged by the local model",
                evidence=Evidence(source="llm", detail=model or "local model"),
            ))
    return edits, findings


def word_spelling_fixes(body: list[tuple[int, str]], authors: list[tuple[int, str]] | None = None,
                        *, ask: Callable[[str, str], dict] | None = None,
                        limit: int = WORD_LIMIT, model: str = ""):
    """SPELL-01 for a Word paper: ``([(paragraph, start, end, before, after, message)], findings)``.

    *body* and *authors* are ``(paragraph index, text)``: the running text,
    then the names and affiliations, searched in that order.
    """
    from src.parser.docx_text import OBJECT

    authors = authors or []
    texts = {index: text for index, text in [*body, *authors]}
    found = _collect([(index, text, text, False) for index, text in body]
                     + [(index, text, text, True) for index, text in authors])

    def where(place) -> str:
        index, position = place
        text = texts[index].replace(OBJECT, "…")
        return " ".join(text[max(0, position - 160):position + 160].split())

    fixed_words, findings = _judge(found, where, ask or ask_model, limit)
    out = []
    for word, places in found:
        fixed = fixed_words.get(word)
        if not fixed:
            continue
        for index, position in places:
            written = texts[index][position:position + len(word)]
            after = _cased_like(fixed, written)
            if written != after:
                out.append((index, position, position + len(word), written, after,
                            _message(written, after)))
    return out, findings


# ---------------------------------------------------------------------------
# Building the accelerator word list from pulled conferences
# ---------------------------------------------------------------------------

def _paper_words(path: Path) -> set[str]:
    if path.suffix.lower() == ".tex":
        text = lb.prose_mask(path.read_text(encoding="utf-8", errors="replace"))
    elif path.suffix.lower() == ".docx":
        from src.corpus.diff import word_paragraphs

        text = "\n".join(word_paragraphs(path))
    else:
        return set()
    return {w.lower() for w in _WORD_RE.findall(text) if len(w) >= 4}


def build_vocabulary(conferences: list[Path], *, min_papers: int = 2) -> list[str]:
    """Words in at least *min_papers* final papers that the English list lacks.

    The editors' final versions, not the authors' originals: a misspelling the
    editors corrected is not taught to the list.
    """
    from collections import Counter

    from src.corpus.index import load

    english: set[str] = set()
    with gzip.open(ENGLISH, "rt", encoding="utf-8") as handle:
        english.update(line.strip() for line in handle if line.strip())
    counts: Counter[str] = Counter()
    for conference in conferences:
        for entry in load(conference).usable:
            main = entry.current.main_file() if entry.current else None
            if main is None:
                continue
            try:
                counts.update(_paper_words(main))
            except Exception:  # noqa: BLE001 — one unreadable paper must not stop a build
                log.debug("ignored", exc_info=True)
    return sorted(w for w, n in counts.items()
                  if n >= min_papers and w not in english
                  and _SUFFIX_RE.sub("", w) not in english)


def _main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "build":
        print("usage: python -m src.checks.spelling build CONFERENCE_FOLDER [...]")
        return 2
    folders = [Path(a) for a in argv[1:]]
    words = build_vocabulary(folders)
    header = ("# Words in at least two final papers of "
              + ", ".join(f.name for f in folders)
              + " that the English list lacks.\n# Rebuild: uv run python -m "
              "src.checks.spelling build " + " ".join(a for a in argv[1:]) + "\n")
    ACCELERATOR.write_text(header + "\n".join(words) + "\n", encoding="utf-8")
    print(f"{len(words)} words written to {ACCELERATOR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
