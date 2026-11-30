"""Grammar of a Word paper, checked on demand by the local model (GRAMMAR-01).

The same model call and the same guard as LaTeX papers (:mod:`src.autofix.grammar`):
the model proposes small fixes per paragraph, and only those
:func:`~src.autofix.grammar.acceptable` passes are kept. What differs is where
the paragraphs come from — the document's running text
(:func:`src.autofix.word_body_fixes.running_text`) — and what a fix becomes: a
correction of a span of a paragraph, like the paper's own, which the desk shows
as a card and Finish writes as a tracked change when accepted.

The results are kept in ``edits_grammar.json`` (``"kind": "word"``) with the
SHA-256 of the .docx they were found in; the desk leaves them out once the file
has changed (:meth:`src.desk.paper.Paper._merge_grammar`).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from src.autofix import grammar
from src.parser.docx_text import OBJECT

GRAMMAR_FILE = grammar.GRAMMAR_FILE
MIN_WORDS = 12


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def paragraphs(doc_path: Path, *, min_words: int = MIN_WORDS) -> list:
    """The running-text paragraphs worth a model call: long enough, mostly words."""
    from src.autofix.word_body_fixes import running_text

    out = []
    for p in running_text(doc_path):
        text = p.text.replace(OBJECT, " ")
        if len(text.split()) < min_words:
            continue
        letters = sum(ch.isalpha() for ch in text)
        if letters < 0.4 * max(len(text), 1):
            continue
        out.append(p)
    return out


def grammar_corrections(doc_path: Path, *, taken: dict[int, list[tuple[int, int]]] | None = None,
                        ask: Callable[[str], list[dict]] | None = None,
                        progress: Callable[[int, int], None] | None = None,
                        model: str = "") -> tuple[list[dict], dict]:
    """GRAMMAR-01 corrections for the paper, and a summary of the run.

    *taken* are spans (per paragraph index) the paper's own corrections already
    own; a fix overlapping one is dropped. Raises when the model answers for no
    paragraph at all, so an earlier check's results are not replaced by nothing.
    """
    from src.autofix.word_body_fixes import span_correction

    ask = ask or grammar.ask_model
    claimed = {index: list(spans) for index, spans in (taken or {}).items()}
    paras = paragraphs(doc_path)
    corrections: list[dict] = []
    summary = {"paragraphs": len(paras), "proposed": 0, "kept": 0, "errors": 0}
    started = time.monotonic()
    for number, p in enumerate(paras):
        # What the model reads: an equation or picture is "…", which no fix may contain.
        shown = p.text.replace(OBJECT, "…")
        flat = " ".join(shown.split())
        try:
            fixes = ask(flat)
        except Exception:  # noqa: BLE001 — counted, and the run goes on
            summary["errors"] += 1
            if summary["errors"] >= 2 and summary["errors"] == number + 1:
                raise                     # nothing has worked yet: the model is not there
            fixes = []
        summary["proposed"] += len(fixes)
        for fix in fixes:
            before = str(fix.get("before", "")).strip()
            after = str(fix.get("after", "")).strip()
            if not grammar.acceptable(flat, before, after):
                continue
            hits = list(re.finditer(grammar._loose(before), shown))
            if len(hits) != 1:
                continue
            a, b = hits[0].span()
            if not p.model.editable(a, b):
                continue                  # touches an equation, a picture or a field
            spans = claimed.setdefault(p.index, [])
            if any(a < cb and ca < b for ca, cb in spans):
                continue
            spans.append((a, b))
            why = str(fix.get("why", "")).strip()[:160]
            corrections.append(span_correction(
                grammar._edit_id(p.text[a:b], after, p.text[max(0, a - 40):a], p.text[b:b + 40]),
                "suggest", "GRAMMAR-01", p.index, p.text, a, b, after,
                "The local model suggests this" + (f": {why}." if why else "."),
                rule="Grammar, judged by the local model", evidence=model or "local model"))
        if progress:
            progress(number + 1, len(paras))
    if paras and summary["errors"] == len(paras):
        raise RuntimeError("the local model did not answer for any paragraph")
    summary["kept"] = len(corrections)
    summary["seconds"] = round(time.monotonic() - started)
    return corrections, summary


def write(out_dir: Path, doc_path: Path, corrections: list[dict], summary: dict,
          model: str = "") -> Path:
    """``edits_grammar.json`` for a Word paper: the corrections and the file they fit."""
    payload = {
        "schema_version": 1,
        "kind": "word",
        "document": Path(doc_path).name,
        "source_sha256": file_sha256(doc_path),
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": model,
        **summary,
        "corrections": corrections,
    }
    path = Path(out_dir) / GRAMMAR_FILE
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


__all__ = ["GRAMMAR_FILE", "file_sha256", "grammar_corrections", "paragraphs", "write"]
