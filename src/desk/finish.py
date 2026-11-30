"""Compiling the paper, and finishing it.

:func:`build_pdf` compiles the paper as it stands (from the editing version,
``Editing_Files/``) for the preview beside the source. :func:`close_paper`
writes the reviewed files, the letter and the summary, and marks the paper
finished. The author's own files are never modified.
"""

from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from src.desk import files, locks, plain, title_check
from src.desk.indico import Conference
from src.desk.letter import letter_text
from src.desk.paper import (
    DeskError,
    Paper,
    compose,
    compose_bib,
    ref_id,
    shorten,
)
from src.desk.paper_view import title_authors_view, view

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Closing a paper
# ---------------------------------------------------------------------------

def close_paper(folder: Path, *, status: str = "done", compile_pdf: bool = True) -> dict:
    """Write the reviewed files and mark the paper finished.

    The author's own files are never modified. ``Editing_Files/`` (the editing
    version) is left as the final version, and the reviewed files, the letter
    and the summary land in ``aiagent_prescreen/`` too.
    """
    paper = Paper(folder)
    if not paper.screened:
        raise DeskError("This paper has not been prepared yet.")

    state = paper.state
    written: list[str] = []

    if paper.kind == "latex" and paper.source:
        final = compose(paper, include_undecided=False)
        final_path = paper.out_dir / f"{paper.paper_id}_final.tex"
        files.write_text(final_path, final)
        written.append(final_path.name)

        replace = {}
        bib_text = compose_bib(paper)
        if bib_text and paper.bib_path is not None:
            bib_final = paper.out_dir / f"{paper.bib_path.stem}_final.bib"
            files.write_text(bib_final, bib_text)
            written.append(bib_final.name)
            replace[paper.bib_path.name] = bib_text

        from src.desk import workfolder

        try:
            workfolder.sync(paper)             # the editing version, as finished
        except OSError:
            pass
        if compile_pdf:
            result = build_pdf(paper, final, f"{paper.paper_id}_final", replace)
            if result is not None and result.success and result.pdf_path \
                    and result.pdf_path.exists():
                written.append(result.pdf_path.name)

    if paper.kind == "word":
        written += _write_reviewed_docx(paper)

    letter = state.letter_override.strip() or letter_text(paper)
    letter_path = paper.out_dir / "author_letter.txt"
    files.write_text(letter_path, letter + "\n")
    written.append(letter_path.name)

    # Set the outcome before writing the summary, so the summary records the
    # state the paper is actually leaving in rather than the one it arrived in.
    state.status = status
    state.closed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state.save(folder)

    summary_path = paper.out_dir / "review_summary.md"
    try:
        tags = view(folder).get("tags", {}).get("chosen", [])
    except Exception:  # noqa: BLE001 — the summary is a record, not a gate
        log.warning("the tags of %s could not be read for its summary", folder.name,
                    exc_info=True)
        tags = []
    files.write_text(summary_path, _summary_markdown(paper, letter, tags))
    written.append(summary_path.name)

    return {"written": written, "status": state.status,
            "status_word": state.status_word}


def uses_biblatex(text: str) -> bool:
    return bool(re.search(r"\\addbibresource|\\printbibliography|biblatex", text))


def build_pdf(paper: Paper, text: str, stem: str, replace: dict[str, str] | None = None):
    """Compile *text* (the paper as it stands) to ``<stem>.pdf`` beside the report.

    Returns the build result, or None when there is no LaTeX on this computer. A
    failed build never stops the editor: the result says what went wrong.
    """
    from src.desk import workfolder
    from src.latex_build import compile_tex

    tex_path = paper.out_dir / f"{stem}.tex"
    # Compiled from the editing version, the working folder: it holds the
    # reviewed .bib and every file's own changes already. Brought up to date
    # under the paper's lock (a request may be showing the paper just now);
    # the build itself, which takes its own copy, runs outside it.
    project_dir = None
    with locks.paper(paper.folder):
        if not tex_path.exists() \
                or tex_path.read_text(encoding="utf-8", errors="replace") != text:
            files.write_text(tex_path, text)
        try:
            if not workfolder.sync(paper)["error"]:
                project_dir = paper.folder / workfolder.EDITING_DIR
        except OSError:
            project_dir = None
    if project_dir is not None:
        replace = {}
    elif replace is None:
        bib_text = compose_bib(paper)
        replace = {paper.bib_path.name: bib_text} if bib_text and paper.bib_path else {}
    try:
        return compile_tex(paper.folder, tex_path, stem, paper.out_dir,
                           use_biblatex=uses_biblatex(text), pdf_name=f"{stem}.pdf",
                           replace_files=replace, project_dir=project_dir)
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001 — a failed proof build must not block the editor
        log.warning("the build of %s stopped before LaTeX answered", stem, exc_info=True)
        return None


def _write_reviewed_docx(paper: Paper) -> list[str]:
    """A Word file carrying only the corrections the editor accepted.

    The file the agent produced when preparing the paper contains every
    correction it proposed.  This one is rebuilt from the author's original
    document with the automatic corrections plus the suggestions the editor
    accepted — so the author never sees a change the editor rejected, and the
    ones they do see are still tracked changes they can accept or reject
    themselves.
    """
    if not paper.source_path or not paper.source_path.exists():
        return []
    # References the editor rewrote themselves: their text replaces the reference,
    # whatever was suggested for it.
    own = []
    for record in paper.reference_records:
        text = paper.state.ref_texts.get(ref_id(record))
        if record.get("origin") == "word" and text is not None:
            own.append((record, text))
    own_numbers = {record.get("n") for record, _text in own}
    accepted = [
        c for c in paper.word_corrections
        if ((c.get("tier") == "auto"
             and paper.state.auto_decision(c.get("id", "")) == "applied")
            or paper.state.decision_for(c.get("id", "")) == "accepted")
        and not (c.get("reference") is not None and c.get("reference") in own_numbers)
    ]
    target = paper.out_dir / f"{paper.source_path.stem}_reviewed.docx"
    added = title_check.word_author_addition(paper.source_path,
                                             title_check.additions(paper.state))
    if not accepted and not added and not own:
        # Nothing to change: hand over a clean copy so there is always one
        # file that is "the reviewed document".
        shutil.copy2(paper.source_path, target)
        return [target.name]

    from src.output.docx_tracked import ParagraphRewrite, write_tracked_docx

    rewrites = []
    worded = paper.state.edit_texts          # "Accept in my words" on the desk
    # Main-text fixes are spans on a paragraph: every accepted span in one
    # paragraph goes into a single rewrite of it, in the editor's words where
    # they gave some.
    spans_by_paragraph: dict[int, tuple[str, list[dict], list[str]]] = {}
    for c in accepted:
        if c.get("spans") and c.get("paragraph_index", -1) >= 0:
            before, spans, checks = spans_by_paragraph.setdefault(
                c["paragraph_index"], (c["before"], [], []))
            own_words = worded.get(c.get("id", ""))
            if own_words is not None and len(c["spans"]) == 1:
                spans.append(dict(c["spans"][0], after=own_words))
            else:
                spans.extend(c["spans"])
            checks.extend(c.get("checks") or [c["check_id"]])
    for index, (before, spans, checks) in sorted(spans_by_paragraph.items()):
        ordered = sorted(spans, key=lambda x: (x["start"], x["end"]))
        # Two accepted corrections of the same words (a grammar fix and a
        # spelling fix, say): the first one stands.
        kept: list[dict] = []
        for span in ordered:
            if kept and span["start"] < kept[-1]["end"]:
                continue
            kept.append(span)
        after = before
        for span in reversed(kept):
            after = after[:span["start"]] + span["after"] + after[span["end"]:]
        if after != before:
            rewrites.append(ParagraphRewrite(
                paragraph_index=index, before=before, after=after,
                author=f"JACoW prescreen ({', '.join(sorted(set(checks)))})",
                spans=[(s["start"], s["end"], s["after"]) for s in kept]))
    from src.workflow.word_prescreen import _rebuild_paragraph

    for c in accepted:
        if c.get("paragraph_index", -1) < 0 or c.get("spans") or c.get("format"):
            continue
        author = f"JACoW prescreen ({', '.join(c.get('checks') or [c['check_id']])})"
        after = c["after"]
        own_words = worded.get(c.get("id", ""))
        if own_words is not None:
            # The editor's wording of the whole reference, put back after its "[n]".
            after = _rebuild_paragraph(c["before"], c.get("shown_before") or c["before"],
                                       own_words) or after
        if after != c["before"]:
            rewrites.append(ParagraphRewrite(paragraph_index=c["paragraph_index"],
                                             before=c["before"], after=after,
                                             author=author))
        # A reference whose link is on its own line is one correction made
        # of two paragraph rewrites; both are accepted or rejected together.
        for extra in c.get("more") or []:
            rewrites.append(ParagraphRewrite(paragraph_index=extra["paragraph_index"],
                                             before=extra["before"], after=extra["after"],
                                             author=author))
    if own:
        for record, text in own:
            index = record.get("paragraph_index", -1)
            before = record.get("paragraph_text") or ""
            if index is None or index < 0 or not before or record.get("paragraph_count", 1) != 1:
                continue        # not one paragraph: listed in the summary, done by hand
            after = _rebuild_paragraph(before, record.get("source", ""), text)
            if after and after != before:
                rewrites.append(ParagraphRewrite(
                    paragraph_index=index, before=before, after=after,
                    author="JACoW prescreen (editor's reference)"))
    if added:
        index, before, after = added
        same = next((r for r in rewrites if r.paragraph_index == index), None)
        if same is not None:
            same.after += after[len(before):]
        else:
            rewrites.append(ParagraphRewrite(
                paragraph_index=index, before=before, after=after,
                author="JACoW prescreen (title and author check)"))
    formats = [(c["paragraph_index"], c["format"],
                f"JACoW prescreen ({', '.join(c.get('checks') or [c['check_id']])})")
               for c in accepted if c.get("format") and c.get("paragraph_index", -1) >= 0]
    try:
        _path, _revisions, _skipped = write_tracked_docx(
            paper.source_path, target, rewrites, formats,
        )
    except Exception as exc:  # noqa: BLE001
        raise DeskError(
            "The reviewed Word file could not be written "
            f"({type(exc).__name__}). Your decisions are saved; the tracked "
            "changes file from preparation is still there."
        ) from exc
    return [target.name]


def _summary_markdown(paper: Paper, letter: str, tags: list[str] | None = None) -> str:
    state = paper.state
    lines = [
        f"# Review summary — {paper.paper_id}",
        "",
        f"Editor: {state.editor or '(not named)'}",
        f"Status: {state.status_word}",
        f"Closed: {state.closed_at or '(open)'}",
    ]
    names = title_authors_view(paper, Conference.open(paper.folder.parent.parent))
    if names:
        lines.append(f"Author/title check: {names['status_word']}")
        for task in names.get("indico_tasks", []):
            lines.append(f"  - [{'x' if task['done'] else ' '}] {task['text']}")
    lines += [
        "",
        "## Corrections applied automatically",
        "",
    ]
    reverted = []
    for edit in paper.auto_edits:
        entry = (f"- line {edit.line}: {plain.label(edit.check_id)} — "
                 f"`{shorten(edit.before, 60)}` → `{shorten(edit.after, 60)}`")
        note = state.edit_notes.get(edit.id, "")
        if state.auto_decision(edit.id) == "applied":
            lines.append(entry)
        else:
            reverted.append(entry + (f"\n  - your note: {note}" if note else ""))
    if not paper.auto_edits:
        lines.append("- none")
    elif len(reverted) == len(paper.auto_edits):
        lines.append("- none left standing; see below")

    if reverted:
        lines += ["", "## Automatic corrections you put back", ""]
        lines += reverted
        lines.append("")
        lines.append(
            "These were applied by the agent and undone by the editor. The "
            "author's own wording stands in the reviewed file, and the letter "
            "does not mention them."
        )

    lines += ["", "## Suggestions and what you decided", ""]
    any_decision = False
    for edit in paper.suggested_edits:
        decision = state.decision_for(edit.id)
        note = state.edit_notes.get(edit.id, "")
        lines.append(
            f"- **{decision}** — line {edit.line}: {plain.label(edit.check_id)} — "
            f"`{shorten(edit.before, 60)}` → `{shorten(edit.after, 60)}`"
            + (f"\n  - your note: {note}" if note else "")
        )
        any_decision = True
    if paper.reorder:
        edit_id = paper.reorder.get("id", "R1")
        lines.append(f"- **{state.decision_for(edit_id)}** — "
                     f"{plain.label('REF-NUM-02')}")
        any_decision = True
    if not any_decision:
        lines.append("- none offered")

    if state.manual_edits:
        lines += ["", "## Changes you made by hand", ""]
        for edit in state.manual_edits:
            lines.append(f"- {edit.file + ', ' if edit.file else ''}line {edit.line}: "
                         f"{edit.summary}"
                         + (f"\n  - {edit.note}" if edit.note else ""))

    if state.ref_texts:
        lines += ["", "## References you wrote yourself", ""]
        for key, text in state.ref_texts.items():
            lines.append(f"- {key}: {shorten(text, 160)}")

    if tags:
        lines += ["", "## JACoW tags", "", ", ".join(tags)]

    if state.editor_notes:
        lines += ["", "## Issues you found", ""]
        for note in state.editor_notes:
            where = f" ({note.where})" if note.where else ""
            audience = "to the author" if note.for_author else "internal"
            lines.append(f"- [{note.severity}] {note.text}{where} — {audience}")

    lines += ["", "## Letter sent to the author", "", "```", letter, "```", ""]
    return "\n".join(lines)
