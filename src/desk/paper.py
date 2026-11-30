"""One paper on the review desk: what the agent prepared, and the text as it stands.

:class:`Paper` reads everything the agent wrote when it prepared the paper (the
corrections, the reference records, the report) together with the editor's
review state. :func:`compose` is the text that results from *accepted automatic
edits, then accepted suggestions, then the structural change, then the editor's
hand edits*, in that order; :func:`compose_bib` is the same for a .bib file.

The rest of the desk builds on this: what the page shows
(:mod:`src.desk.paper_view`), the letter to the author (:mod:`src.desk.letter`),
and compiling and finishing the paper (:mod:`src.desk.finish`). Nothing here
writes a file, and the author's original files are never touched.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from src.desk import title_check
from src.desk.state import (
    ManualEdit,
    ReviewState,
    _guess_paper_id,
    bib_id,
)
from src.edits import EditSet

log = logging.getLogger(__name__)


class WordChange:
    """A Word paragraph correction, wearing the same shape as an Edit."""

    def __init__(self, data: dict) -> None:
        self._d = data
        self.id = data.get("id", "")
        self.check_id = data.get("check_id", "FMT-REF-01")
        self.line = data.get("reference")
        self.before = data.get("shown_before") or data.get("before", "")
        self.after = data.get("shown_after") or data.get("after", "")
        self.message = data.get("message", "")
        self.rule = data.get("rule") or ("JACoW Annex B: reference layout"
                                         if self.line is not None else "")
        self.context_before = ""
        self.context_after = ""

    @property
    def span(self) -> dict | None:
        """The one span this correction changes, or None (a whole reference, a format)."""
        spans = self._d.get("spans") or []
        return spans[0] if len(spans) == 1 else None

    @property
    def span_before(self) -> str:
        """The words the correction replaces (the editor's wording replaces these)."""
        span = self.span
        if span is None:
            return self._d.get("before", "")
        return (self._d.get("before") or "")[span["start"]:span["end"]]

    @property
    def span_after(self) -> str:
        span = self.span
        return span["after"] if span is not None else self._d.get("after", "")

    @property
    def paragraph(self) -> dict:
        return self._d


class DeskError(RuntimeError):
    """Something the editor needs told about in plain words."""


def _read_json(path: Path) -> dict:
    """The JSON object in *path*; ``{}`` when there is none, or it cannot be read."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("%s could not be read", path, exc_info=True)
        return {}
    return data if isinstance(data, dict) else {}


def shorten(text: str, width: int = 110) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= width else flat[: width - 1] + "…"


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

class Paper:
    """Everything on disk about one submission, loaded once."""

    def __init__(self, folder: Path) -> None:
        from src.workflow.prescreen import detect_source_format

        self.folder = folder
        self.out_dir = folder / "aiagent_prescreen"
        self.kind = detect_source_format(folder)
        self.report = _read_json(self.out_dir / "report.json")
        self.structural = _read_json(self.out_dir / "structural.json")
        self.state = ReviewState.load(folder)
        self.editset: EditSet | None = None
        self.word_corrections: list[dict] = _read_json(
            self.out_dir / "word_edits.json"
        ).get("corrections", [])

        editset_path = self.out_dir / "edits.json"
        if editset_path.exists():
            try:
                self.editset = EditSet.read(editset_path)
            except Exception:  # noqa: BLE001 — shown as a paper with no corrections
                log.warning("%s could not be read", editset_path, exc_info=True)
                self.editset = None

        # The .bib file's own edits (biblatex papers), with ids of their own.
        self.bib_editset: EditSet | None = None
        bib_edits_path = self.out_dir / "edits_bib.json"
        if bib_edits_path.exists():
            try:
                self.bib_editset = EditSet.read(bib_edits_path)
                for edit in self.bib_editset.edits:
                    edit.id = bib_id(edit.id)
            except Exception:  # noqa: BLE001 — shown as a .bib with no corrections
                log.warning("%s could not be read", bib_edits_path, exc_info=True)
                self.bib_editset = None

        # One record per reference, written when the paper was prepared.
        refs = _read_json(self.out_dir / "references.json")
        self.has_reference_records = "references" in refs
        self.reference_records: list[dict] = refs.get("references", [])
        self.references_file: str = refs.get("file", "")
        self.bib_path = self._find_bib()
        self.bib_source = ""
        if self.bib_path is not None:
            self.bib_source = self.bib_path.read_text(encoding="utf-8", errors="replace")

        self.source_path = self._find_source()
        self.source = ""
        if self.source_path and self.source_path.suffix.lower() == ".tex":
            self.source = self.source_path.read_text(encoding="utf-8", errors="replace")

        # The local model's grammar suggestions, asked for on the desk.
        self.grammar: dict = {}
        self._merge_grammar()

        if not self.state.paper_id:
            # As the worklist names it, so a pulled paper is not called "original".
            self.state.paper_id = self.report.get("paper_id") or _guess_paper_id(folder)

    def _merge_grammar(self) -> None:
        """Add the grammar suggestions (``edits_grammar.json``) to the paper's own.

        Each must still sit where it was found and must not overlap a
        suggestion the paper was prepared with; one that fails either is left
        out. Suggestions made on another version of the source are all left
        out, and :attr:`grammar` says so (``stale``).
        """
        from src.autofix import grammar
        from src.edits import Edit, sha256

        data = grammar.read(self.out_dir)
        if not data:
            return
        self.grammar = {k: v for k, v in data.items() if k not in ("edits", "corrections")}
        if self.kind == "word" or data.get("kind") == "word":
            self._merge_word_grammar(data)
            return
        if not self.editset or not self.source:
            return
        if data.get("source_sha256") != sha256(self.source):
            self.grammar["stale"] = True
            return
        taken = [(e.start, max(e.end, e.start + 1)) for e in self.editset.edits]
        merged = 0
        for raw in data.get("edits") or []:
            try:
                edit = Edit.model_validate(raw)
            except ValueError:
                continue
            if self.source[edit.start:edit.end] != edit.before:
                continue
            if any(edit.start < b and a < edit.end for a, b in taken):
                continue
            taken.append((edit.start, edit.end))
            self.editset.edits.append(edit)
            merged += 1
        self.editset.edits.sort(key=lambda e: (e.start, e.end))
        self.grammar["shown"] = merged

    def _merge_word_grammar(self, data: dict) -> None:
        """A Word paper's grammar corrections, added to its own when the .docx is unchanged."""
        from src.autofix.word_grammar import file_sha256

        if self.kind != "word" or data.get("kind") != "word" or self.source_path is None:
            return
        try:
            current = file_sha256(self.source_path)
        except OSError:
            return
        if data.get("source_sha256") != current:
            self.grammar["stale"] = True
            return
        taken: dict[int, list[tuple[int, int]]] = {}
        for c in self.word_corrections:
            for span in c.get("spans") or []:
                taken.setdefault(c.get("paragraph_index", -1), []).append(
                    (span["start"], max(span["end"], span["start"] + 1)))
        merged = 0
        for c in data.get("corrections") or []:
            spans = c.get("spans") or []
            if len(spans) != 1 or not c.get("id"):
                continue
            a, b = spans[0]["start"], max(spans[0]["end"], spans[0]["start"] + 1)
            mine = taken.setdefault(c.get("paragraph_index", -1), [])
            if any(a < y and x < b for x, y in mine):
                continue
            mine.append((a, b))
            self.word_corrections.append(c)
            merged += 1
        self.grammar["shown"] = merged

    @property
    def screened(self) -> bool:
        return bool(self.report)

    @property
    def paper_id(self) -> str:
        return self.state.paper_id or self.report.get("paper_id", self.folder.name)

    def _find_bib(self) -> Path | None:
        """The .bib file the .bib edits and records were made against, if any."""
        if self.kind != "latex" or not (self.bib_editset or any(
                r.get("origin") == "bib" for r in self.reference_records)):
            return None
        from src.workflow.prescreen import _find_bibs

        try:
            bibs = _find_bibs(self.folder)
        except Exception:  # noqa: BLE001
            log.debug("ignored", exc_info=True)
            return None
        wanted = self.bib_editset.file if self.bib_editset else self.references_file
        for bib in bibs:
            if bib.name == wanted:
                return bib
        return bibs[0] if bibs else None

    def _find_source(self) -> Path | None:
        from src.workflow.prescreen import _find_tex

        if self.kind == "latex":
            try:
                return _find_tex(self.folder)
            except FileNotFoundError:
                return None
        if self.kind == "word":
            from src.workflow.word_prescreen import _find_word_doc

            try:
                return _find_word_doc(self.folder)
            except FileNotFoundError:
                return None
        return None

    # -- selections -----------------------------------------------------
    @property
    def auto_edits(self) -> list:
        """Automatic changes, whatever the source format.

        Word corrections are modelled the same way as LaTeX span edits so the
        desk has one notion of "a change" and the editor has one place to
        decide.  They are returned as light objects with the same attribute
        names rather than as real :class:`~src.edits.Edit` instances, because a
        Word revision is a paragraph replacement and has no character span in
        a source file.
        """
        if self.editset:
            return self.editset.auto
        return [WordChange(c) for c in self.word_corrections
                if c.get("tier") == "auto"]

    @property
    def suggested_edits(self) -> list:
        if self.editset:
            return self.editset.suggested
        return [WordChange(c) for c in self.word_corrections
                if c.get("tier") != "auto"]

    @property
    def reorder(self):
        reorder = self.structural.get("reorder")
        if not reorder:
            return None
        if reorder.get("desired_order") == reorder.get("current_order"):
            return None
        return reorder

    @property
    def bib_auto(self) -> list:
        return self.bib_editset.auto if self.bib_editset else []

    @property
    def bib_suggested(self) -> list:
        return self.bib_editset.suggested if self.bib_editset else []

    def suggested_ids(self) -> list[str]:
        ids = [edit.id for edit in self.suggested_edits]
        ids += [edit.id for edit in self.bib_suggested]
        if self.reorder:
            ids.append(self.reorder.get("id", "R1"))
        return ids

    def find_edit(self, edit_id: str):
        """An edit (or Word correction) by id, wherever it lives; None if unknown."""
        for edit in [*self.auto_edits, *self.suggested_edits, *self.bib_auto,
                     *self.bib_suggested]:
            if edit.id == edit_id:
                return edit
        return None


# ---------------------------------------------------------------------------
# Composing the reviewed text
# ---------------------------------------------------------------------------

def compose(paper: Paper, *, include_undecided: bool = False) -> str:
    """The paper as it stands: automatic + accepted + structural + hand edits.

    Applied in that order, because each stage is expressed against the output
    of the previous one. ``include_undecided`` previews the suggestions the
    editor has not answered yet; the files written on close never do.
    """
    if paper.kind != "latex" or not paper.source:
        return ""

    text = paper.source
    spans = _chosen_spans(paper, paper.auto_edits, paper.suggested_edits,
                          include_undecided=include_undecided) if paper.editset else []
    spans = _with_ref_texts(paper, paper.source, spans, origin="bibitem")
    if spans:
        text = _apply_spans(paper.source, spans)

    reorder = paper.reorder
    if reorder:
        decision = paper.state.decision_for(reorder.get("id", "R1"))
        if decision == "accepted" or (include_undecided and decision == "undecided"):
            from src.autofix.structural import (
                ReorderPlan,
                StructuralConflict,
                apply_reorder,
            )

            try:
                text = apply_reorder(text, ReorderPlan.model_validate(reorder))
            except StructuralConflict:
                pass  # reported by the checks; not worth blocking the view

    for edit in paper.state.manual_edits:
        if not edit.file:                  # other files' lines: workfolder.edited_texts
            text = _apply_manual(text, edit)
    return title_check.add_authors_latex(text, title_check.additions(paper.state))


CONFLICT = ("The author's file has changed since this paper was prepared, so the "
            "corrections no longer line up. Press “Prepare this paper” again — your "
            "decisions and notes are kept.")


def ref_id(record: dict) -> str:
    """A reference's id on the desk: ``bibitem:key``, ``word:3`` or ``bib:key``."""
    return f"{record.get('origin', '')}:{record.get('key', '')}"


def _chosen_spans(paper: Paper, auto: list, suggested: list, *,
                  include_undecided: bool = False) -> list[tuple[int, int, str, str]]:
    """``(start, end, before, after)`` for every edit that stands, in the editor's wording."""
    state = paper.state
    spans = [(e.start, e.end, e.before, e.after) for e in auto
             if state.auto_decision(e.id) == "applied"]
    for edit in suggested:
        decision = state.decision_for(edit.id)
        if decision == "accepted" or (include_undecided and decision == "undecided"):
            spans.append((edit.start, edit.end, edit.before,
                          state.edit_texts.get(edit.id, edit.after)))
    return spans


def _with_ref_texts(paper: Paper, source: str, spans: list, *, origin: str) -> list:
    """*spans* with each reference the editor rewrote replaced by their text.

    The editor's text replaces the whole reference, so any edit inside it gives way.
    The reference's own leading and trailing white space (a \\bibitem body's line
    break and indent) is kept.
    """
    for record in paper.reference_records:
        text = paper.state.ref_texts.get(ref_id(record))
        if record.get("origin") != origin or text is None or record.get("start") is None:
            continue
        start, end = record["start"], record["end"]
        before = source[start:end]
        lead = before[: len(before) - len(before.lstrip())]
        trail = before[len(before.rstrip()):]
        spans = [sp for sp in spans if sp[1] <= start or sp[0] >= end]
        spans.append((start, end, before, lead + text.strip() + trail))
    return spans


def _apply_spans(source: str, spans: list) -> str:
    for start, end, before, _after in spans:
        if source[start:end] != before:
            raise DeskError(CONFLICT)
    text = source
    for start, end, _before, after in sorted(spans, key=lambda sp: sp[0], reverse=True):
        text = text[:start] + after + text[end:]
    return text


def compose_bib(paper: Paper) -> str:
    """The .bib as it stands: automatic + accepted edits + the editor's own entries.

    Empty when the paper has no .bib edits or records.
    """
    if not paper.bib_source:
        return ""
    spans = _chosen_spans(paper, paper.bib_auto, paper.bib_suggested)
    spans = _with_ref_texts(paper, paper.bib_source, spans, origin="bib")
    return _apply_spans(paper.bib_source, spans) if spans else paper.bib_source


def _apply_manual(text: str, edit: ManualEdit) -> str:
    """Replace the editor's line, locating it by content then by number."""
    lines = text.splitlines(keepends=True)
    index = edit.line - 1
    ending = ""

    def _split(line: str) -> tuple[str, str]:
        stripped = line.rstrip("\r\n")
        return stripped, line[len(stripped):]

    if 0 <= index < len(lines):
        body, ending = _split(lines[index])
        if body == edit.before:
            lines[index] = edit.after + (ending or "\n")
            return "".join(lines)

    for position, line in enumerate(lines):
        body, ending = _split(line)
        if body == edit.before:
            lines[position] = edit.after + (ending or "\n")
            return "".join(lines)
    return text  # the line is gone; the edit is kept in the record, not applied


def stale_manual_edits(paper: Paper) -> list[str]:
    """Ids of hand edits whose line can no longer be found."""
    text = compose(paper, include_undecided=False)
    missing = []
    for edit in paper.state.manual_edits:
        if edit.file:
            continue
        if edit.before not in text and edit.after not in text:
            missing.append(edit.id)
    return missing
