"""Everything the page shows about one paper, as a single JSON payload.

:func:`view` gathers the four tabs: the title and authors against Indico, the
references side by side, the source with every suggestion in place (and the
file tree beside it), and the editor's panel. Suggestions carry plain-English
headings, and problems are sorted by who has to act on them.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from src.desk import plain, title_check
from src.desk.indico import Conference
from src.desk.letter import letter_text
from src.desk.paper import Paper, WordChange, compose, ref_id, shorten
from src.desk.state import (
    ReviewState,
    finding_key,
    hold_view,
)

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# The view an editor sees
# ---------------------------------------------------------------------------

def view(folder: Path, *, default_editor: str = "") -> dict:
    """One paper, as the desk renders it.

    *default_editor* is the name typed at the top of the desk. It signs the
    drafted letter for a paper the editor has not touched yet, so the draft
    never arrives addressed from "the editorial team" when they have told the
    desk who they are.
    """
    paper = Paper(folder)
    state = paper.state
    if default_editor and not state.editor:
        state.editor = default_editor
    conference = Conference.open(folder.parent.parent)
    held = conference.assignment(folder, me=default_editor) if conference else None
    indico = held.model_dump() if held else None
    title_authors = title_authors_view(paper, conference, indico_url=held.url if held else "")

    if not paper.screened:
        return {
            "folder": str(folder),
            "name": folder.name,
            "paper_id": paper.paper_id,
            "kind": paper.kind,
            "screened": False,
            "indico": indico,
            "title_authors": title_authors,
            "message": (
                "This paper has not been prepared yet. Press “Prepare this paper” "
                "and the agent will read it, apply the safe corrections and list "
                "anything that needs you."
            ),
        }

    scopes = _Scopes(paper)
    decisions = [_decision_card(edit, state) for edit in paper.suggested_edits]
    decisions += [_decision_card(edit, state) for edit in paper.bib_suggested]
    if paper.reorder:
        decisions.insert(0, _reorder_card(paper.reorder, state))

    applied = [_applied_card(edit, state) for edit in paper.auto_edits]
    applied += [_applied_card(edit, state) for edit in paper.bib_auto]
    bib_ids = {edit.id for edit in [*paper.bib_auto, *paper.bib_suggested]}
    for card in decisions + applied:
        if card["kind"] == "reorder":
            card["scope"], card["ref"] = "reference", ""
            continue
        edit = paper.find_edit(card["id"])
        card["scope"], card["ref"] = scopes.of_edit(edit, bib=card["id"] in bib_ids)
        if card["id"] in bib_ids:
            card["line_label"] = f"line {edit.line} of {paper.bib_editset.file}"
        card["edited_text"] = state.edit_texts.get(card["id"])
        if isinstance(edit, WordChange) and edit.span is not None:
            # "Modify…" words the change itself, not the text shown around it.
            card["modify_before"], card["modify_after"] = edit.span_before, edit.span_after
            if card["edited_text"] is not None:
                text = edit.paragraph.get("before") or ""
                span = edit.span
                card["edited_shown"] = (
                    ("…" if span["start"] > 30 else "")
                    + text[max(0, span["start"] - 30):span["start"]] + card["edited_text"]
                    + text[span["end"]:span["end"] + 30])

    findings = _finding_cards(
        paper.report.get("findings", []), state,
        covered=_covered_by_corrections(paper),
    )
    for card in findings:
        card["scope"], card["ref"] = scopes.of_finding(card)
    references = _references_view(paper, findings)
    tree = _tree_view(paper)

    return {
        "folder": str(folder),
        "name": folder.name,
        "paper_id": paper.paper_id,
        "title": plain.readable_title(paper.report.get("title", "")),
        "authors": paper.report.get("authors", []),
        "kind": paper.kind,
        "screened": True,
        "status": state.status,
        "status_word": state.status_word,
        "editor": state.editor,
        "indico": indico,
        "title_authors": title_authors,
        "build": paper.report.get("build", ""),
        "generated_at": paper.report.get("generated_at", ""),
        "paper_note": state.paper_note,
        "counts": {
            "applied": sum(1 for a in applied if a["decision"] == "applied"),
            "reverted": sum(1 for a in applied if a["decision"] == "reverted"),
            "to_decide": sum(1 for d in decisions if d["decision"] == "undecided"),
            "accepted": sum(1 for d in decisions if d["decision"] == "accepted"),
            "rejected": sum(1 for d in decisions if d["decision"] == "rejected"),
            "must_fix": sum(1 for f in findings if f["severity"] == "error"),
            "worth_a_look": sum(1 for f in findings if f["severity"] == "warning"),
            "my_notes": len(state.editor_notes),
            "my_edits": len(state.manual_edits),
        },
        "decisions": decisions,
        "applied": applied,
        "findings": findings,
        "my_notes": [note.model_dump() for note in state.editor_notes],
        "my_edits": [
            {**edit.model_dump(), "summary": edit.summary}
            for edit in state.manual_edits
        ],
        "letter": letter_text(paper),
        "letter_override": state.letter_override,
        "files": _files(paper),
        "source": _source_view(paper),
        "lookups": paper.report.get("lookups", []),
        "references": references,
        "body": _body_view(paper),
        "tags": _tags_view(paper, decisions, applied, findings, references),
        "hold": hold_view(state),
        "pdf": _pdf_view(paper),
        "reprepared": state.reprepared[-1] if state.reprepared else None,
        "tree": tree,
        # The last grammar check (src.autofix.grammar); the desk adds whether
        # the model is there and whether a check is running.
        "grammar": dict(paper.grammar),
    }


def _tree_view(paper: Paper) -> dict | None:
    """The file tree of the paper tab, with ``Editing_Files/`` brought up to date.

    Never in the way of the page: a folder that cannot be written is reported
    in the tree, not raised.
    """
    from src.desk import workfolder

    if paper.kind != "latex" or not paper.source:
        return None
    try:
        synced = workfolder.sync(paper)
    except OSError as exc:
        synced = {"error": f"the editing version could not be written: {exc}", "edited": []}
    return workfolder.tree(paper, synced)


def title_authors_view(paper: Paper, conference: Conference | None, *,
                   indico_url: str = "") -> dict | None:
    """The title and author check's panel, for a paper Indico knows."""
    record = conference.record(paper.folder) if conference else None
    return title_check.view(
        front=title_check.front_for(paper.folder, paper.report) if record else None,
        prepared=paper.screened, state=paper.state, record=record,
        paper_id=paper.paper_id, event=paper.folder.parent.parent.name,
        indico_url=indico_url,
    )


def _applied_card(edit, state: ReviewState) -> dict:
    """One correction the agent made without asking — and how to undo it.

    Carries the same fields as a decision card, because an editor looking at
    an automatic correction wants exactly what they want for a suggestion:
    what changed, why, where, and a way to put it back.
    """
    explanation = plain.explain(edit.check_id)
    return {
        "id": edit.id,
        "kind": "applied",
        "check_id": edit.check_id,
        "heading": explanation.label,
        "why": explanation.why,
        "detail": edit.message,
        "rule": edit.rule or "",
        "line": edit.line,
        "line_label": (("reference " + str(edit.line)) if edit.line is not None else "")
                      if isinstance(edit, WordChange)
                      else ("line " + str(edit.line) if edit.line else ""),
        "before": edit.before,
        "after": edit.after,
        "context_before": edit.context_before,
        "context_after": edit.context_after,
        "decision": state.auto_decision(edit.id),
        "note": state.edit_notes.get(edit.id, ""),
    }


def _decision_card(edit, state: ReviewState) -> dict:
    explanation = plain.explain(edit.check_id)
    return {
        "id": edit.id,
        "kind": "edit",
        "check_id": edit.check_id,
        "heading": explanation.label,
        "why": explanation.why,
        "detail": edit.message,
        "rule": edit.rule or "",
        "line": edit.line,
        "line_label": (("reference " + str(edit.line)) if edit.line is not None else "")
                      if isinstance(edit, WordChange)
                      else ("line " + str(edit.line) if edit.line else ""),
        "before": edit.before,
        "after": edit.after,
        "context_before": edit.context_before,
        "context_after": edit.context_after,
        "decision": state.decision_for(edit.id),
        "note": state.edit_notes.get(edit.id, ""),
        "evidence": (
            f"{plain.EXPLANATIONS.get(edit.check_id, plain._FALLBACK).owner_label}"
            if False else ""
        ),
    }


def _reorder_card(reorder: dict, state: ReviewState) -> dict:
    explanation = plain.explain("REF-NUM-02")
    current = reorder.get("current_order", [])
    desired = reorder.get("desired_order", [])

    def _order(keys: list[str]) -> str:
        shown = "  ".join(f"[{i}] {k}" for i, k in enumerate(keys[:8], start=1))
        return shown + (f"   (+{len(keys) - 8} more)" if len(keys) > 8 else "")

    edit_id = reorder.get("id", "R1")
    return {
        "id": edit_id,
        "kind": "reorder",
        "check_id": "REF-NUM-02",
        "heading": explanation.label,
        "why": explanation.why,
        "detail": reorder.get("message", ""),
        "rule": reorder.get("rule", ""),
        "line": None,
        "before": _order(current),
        "after": _order(desired),
        "context_before": "",
        "context_after": "",
        "decision": state.decision_for(edit_id),
        "note": state.edit_notes.get(edit_id, ""),
        "evidence": "",
    }


def _covered_by_corrections(paper: Paper) -> set[tuple[object, object]]:
    """``(check_id, reference)`` pairs that a Word correction already handles.

    The Word path emits both a finding ("reference 1 was reformatted") and a
    correction the editor decides on. Showing both means the same reference
    appears under *Your decisions* and again under *Problems*, which is the
    double-reporting the LaTeX side already suppresses.
    """
    covered: set[tuple[object, object]] = set()
    for correction in paper.word_corrections:
        # A correction the editor put back no longer handles anything, so the
        # finding it was hiding has to come back with it.
        if (correction.get("tier") == "auto"
                and paper.state.auto_decision(correction.get("id", "")) != "applied"):
            continue
        reference = correction.get("reference")
        for check_id in correction.get("checks") or [correction.get("check_id")]:
            covered.add((check_id, reference))
    return covered


def _finding_cards(
    findings: list[dict],
    state: ReviewState,
    covered: set[tuple[object, object]] | None = None,
) -> list[dict]:
    cards = []
    for finding in findings:
        check_id = finding.get("check_id", "")
        if covered and (check_id, finding.get("line")) in covered:
            continue
        explanation = plain.explain(check_id)
        severity = finding.get("severity", "info")
        owner = plain.owner(check_id, severity)
        key = finding_key(check_id, finding.get("line"), finding.get("original"))
        cards.append({
            "key": key,
            "check_id": check_id,
            "heading": explanation.label,
            "why": explanation.why,
            "detail": finding.get("message", ""),
            "owner": owner,
            "owner_label": plain._OWNER_LABELS.get(owner, owner),
            "severity": severity,
            "severity_word": plain.severity_word(severity),
            "ask": explanation.ask_phrase(),
            "line": finding.get("line"),
            "original": shorten(finding.get("original") or "", 240),
            "suggested": shorten(finding.get("suggested") or "", 240),
            "handled": bool(state.handled.get(key)),
            "note": state.finding_notes.get(key, ""),
        })
    order = {"error": 0, "warning": 1, "info": 2}
    cards.sort(key=lambda c: (order.get(c["severity"], 3), c["heading"]))
    return cards


def _files(paper: Paper) -> list[dict]:
    """Files worth offering the editor, with plain names."""
    wanted = [
        (f"{paper.paper_id}_edited.pdf", "The corrected paper (PDF)"),
        (f"{paper.paper_id}_final.pdf", "Your reviewed paper (PDF)"),
        (f"{paper.paper_id}_edited.tex", "The corrected source"),
        (f"{paper.paper_id}_final.tex", "Your reviewed source"),
        ("author_letter.txt", "Letter to the author"),
        ("report.md", "Full technical report"),
    ]
    files = []
    for name, label in wanted:
        path = paper.out_dir / name
        if path.exists():
            files.append({"name": name, "label": label,
                          "size": path.stat().st_size})
    for tracked in sorted(paper.out_dir.glob("*_tracked.docx")):
        files.append({"name": tracked.name,
                      "label": "Word file with tracked changes",
                      "size": tracked.stat().st_size})
    for tracked in sorted(paper.out_dir.glob("*_reviewed.docx")):
        files.append({"name": tracked.name,
                      "label": "Your reviewed Word file",
                      "size": tracked.stat().st_size})
    original_pdf = sorted((paper.folder / "PDF").glob("*.pdf")) if (
        paper.folder / "PDF").is_dir() else []
    for pdf in original_pdf[:1]:
        files.append({"name": f"../PDF/{pdf.name}",
                      "label": "The author's original PDF",
                      "size": pdf.stat().st_size})
    return files


def _source_view(paper: Paper) -> dict:
    """The source with line numbers, so the editor can change anything.

    Only LaTeX sources are editable line by line here. A Word submission is
    edited in Word — that is what the tracked-changes file is for — so the desk
    offers its reference list instead.
    """
    if paper.kind != "latex" or not paper.source:
        return {"editable": False, "lines": [], "note": (
            "This is a Word submission, so the text itself is edited in Word. "
            "Decide on the corrections here and press Finish; you will get a Word "
            "file containing only the ones you accepted, as tracked changes. "
            "Anything else you spot goes under “Your notes” and into the letter."
        )}

    working = compose(paper, include_undecided=False)
    touched = {
        edit.line for edit in paper.auto_edits
        if paper.state.auto_decision(edit.id) == "applied"
    } | {
        edit.line for edit in paper.suggested_edits
        if paper.state.decision_for(edit.id) == "accepted"
    }
    manual = {edit.line for edit in paper.state.manual_edits if not edit.file}
    return {
        "editable": True,
        "note": (
            "This is the paper as it stands now, with the corrections you have "
            "accepted already in place. Click any line to change it yourself."
        ),
        "lines": [
            {
                "n": number,
                "text": text,
                "changed": number in touched,
                "mine": number in manual,
            }
            for number, text in enumerate(working.splitlines(), start=1)
        ],
    }


# ---------------------------------------------------------------------------
# Where each change and finding belongs: the title and authors, the reference
# list, or the body of the paper
# ---------------------------------------------------------------------------

_TITLE_CHECKS = frozenset({"FMT-TITLE-02", "FMT-AUTH-01", "FMT-AFF-01", "WORD-TITLE-01",
                           "WORD-AUTH-02", "WORD-TITLE-03"})


_REFERENCE_PREFIXES = ("REF-", "DOI-", "CITE-", "BIB-", "PROC-REQ-", "FMT-REF-")


_REFERENCE_CHECKS = frozenset({"URL-AS-DOI-01", "TITLE-01", "AUTH-01", "AUTH-02",
                               "JACOW-CLS-02", "JACOW-CLS-03", "FMT-TITLE-03",
                               "WORD-REFSPACE-01"})


_LABEL = re.compile(r"^Reference (\{[^}]*\}|\[\d+\])")


class _Scopes:
    """Sorts changes and findings into the desk's tabs."""

    def __init__(self, paper: Paper) -> None:
        self.paper = paper
        records = paper.reference_records
        self.ids = {ref_id(r) for r in records}
        self.by_edit = {eid: ref_id(r) for r in records for eid in r.get("edit_ids") or []}
        self.spans = [(r["start"], r["end"], ref_id(r)) for r in records
                      if r.get("origin") == "bibitem" and r.get("start") is not None]
        self.lines = [(r.get("line") or 0, r.get("end_line") or r.get("line") or 0, ref_id(r))
                      for r in records if r.get("origin") == "bibitem"]
        block = (re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}",
                           paper.source, re.DOTALL) if paper.source else None)
        self.block = block.span() if block else None

    def _by_key(self, key: str) -> str:
        for origin in ("bibitem", "bib", "word"):
            if f"{origin}:{key}" in self.ids:
                return f"{origin}:{key}"
        return ""

    def of_edit(self, edit, *, bib: bool = False) -> tuple[str, str]:
        if edit is None:
            return "body", ""
        if bib:
            return "reference", self.by_edit.get(edit.id, "")
        if isinstance(edit, WordChange):
            number = edit.paragraph.get("reference")
            if number is not None:
                return "reference", (f"word:{number}" if f"word:{number}" in self.ids else "")
            return ("title" if edit.check_id in _TITLE_CHECKS else "body"), ""
        ref = self.by_edit.get(edit.id) or next(
            (rid for a, b, rid in self.spans if a <= edit.start and edit.end <= b), "")
        if ref:
            return "reference", ref
        if self.block and self.block[0] <= edit.start < self.block[1]:
            return "reference", ""
        return ("title" if edit.check_id in _TITLE_CHECKS else "body"), ""

    def of_finding(self, card: dict) -> tuple[str, str]:
        check_id = card.get("check_id", "")
        match = _LABEL.match(card.get("detail") or "")
        ref = self._by_key(match.group(1)[1:-1]) if match else ""
        line = card.get("line")
        if not ref and isinstance(line, int) and self.paper.kind == "latex":
            ref = next((rid for a, b, rid in self.lines if a <= line <= b), "")
        if ref:
            return "reference", ref
        if check_id in _TITLE_CHECKS:
            return "title", ""
        if check_id.startswith(_REFERENCE_PREFIXES) or check_id in _REFERENCE_CHECKS:
            return "reference", ""
        return "body", ""


# ---------------------------------------------------------------------------
# The References tab: each reference as written, beside what it becomes
# ---------------------------------------------------------------------------

#: Findings that ask for a DOI: answered when the rewrite carries one.
_DOI_WANTED = frozenset({"URL-AS-DOI-01", "DOI-REQ-01", "DOI-MISSING-01",
                         "DOI-FMT-02", "DOI-FMT-01", "DOI-FMT-03"})


#: Problems the desk cannot fix by itself: the reference is shown red.
_BLOCKING = frozenset({"REF-KIND", "REF-DOI-WRONG", "REF-MISSING", "FMT-REF-03",
                       "REF-INT-01", "REF-INT-02", "WORD-TRACK-01"})


def _is_auto(edit) -> bool:
    if isinstance(edit, WordChange):
        return edit.paragraph.get("tier") == "auto"
    return getattr(edit, "tier", None) is not None and edit.tier.value == "auto"


def _ref_with(text: str, record: dict, edits: list, keep) -> str:
    """The reference with the edits *keep* chooses applied, as the author's layout has it."""
    start, end = record["start"], record["end"]
    body = text[start:end]
    for edit in sorted((e for e in edits if keep(e)), key=lambda e: e.start, reverse=True):
        if start <= edit.start and edit.end <= end:
            body = body[:edit.start - start] + edit.after + body[edit.end - start:]
    return body.strip()


def _references_view(paper: Paper, findings: list[dict]) -> dict:
    """One row per reference: the source, the result, and how sure the desk is.

    ``status`` is ``fixed`` (rewritten, nothing missing: green), ``problem``
    (something the desk cannot put right by itself: red) or ``ok`` (already in
    Appendix B's layout, or nothing to change).
    """
    state = paper.state
    by_ref: dict[str, list[dict]] = {}
    for card in findings:
        if card.get("ref"):
            by_ref.setdefault(card["ref"], []).append(card)
    rows = []
    for record in paper.reference_records:
        rid = ref_id(record)
        origin = record.get("origin", "")
        # Every edit inside the reference: the whole rewrite, or (when there is
        # none) the narrow fixes, decided together as one.
        edits = [e for e in (paper.find_edit(i) for i in (record.get("edit_ids") or [])) if e]
        whole = paper.find_edit(record.get("edit_id") or "") if record.get("edit_id") else None
        if whole is not None:
            edits = [whole]
        edit = edits[0] if edits else None
        auto_ids = [e.id for e in edits if _is_auto(e)]
        suggest_ids = [e.id for e in edits if not _is_auto(e)]
        auto = bool(edits) and not suggest_ids
        decision = ""
        if auto:
            decision = ("reverted" if all(state.auto_decision(i) == "reverted" for i in auto_ids)
                        else "applied")
        elif suggest_ids:
            said = {state.decision_for(i) for i in suggest_ids}
            decision = said.pop() if len(said) == 1 else "undecided"
        proposed, standing = "", ""
        if whole is not None:
            proposed = whole.after.strip() if origin == "bibitem" else whole.after
        elif edits and record.get("start") is not None:
            text = paper.bib_source if origin == "bib" else paper.source
            proposed = _ref_with(text, record, edits, lambda e: True)
            standing = _ref_with(text, record, edits, lambda e: (
                state.auto_decision(e.id) == "applied" if _is_auto(e)
                else state.decision_for(e.id) == "accepted"))
        problems = list(record.get("problems") or [])
        seen = {(p["code"], p["message"]) for p in problems}
        has_doi = bool(re.search(r"\\doi\{|\bdoi\s*[:=]|doi\.org/", proposed or ""))
        for card in by_ref.get(rid, []):
            if has_doi and card["check_id"] in _DOI_WANTED:
                continue        # the rewrite gives the DOI this finding asked for
            message = _LABEL.sub("", card.get("detail") or "").lstrip(": ").strip()
            if (card["check_id"], message) in seen:
                continue
            seen.add((card["check_id"], message))
            problems.append({"code": card["check_id"], "message": message or card["why"],
                             "field": "", "severity": card["severity"], "key": card["key"],
                             "handled": card["handled"]})
        blocking = [p for p in problems
                    if p["code"] in _BLOCKING or p.get("severity") == "error"]
        status = ("problem" if record.get("missing") or blocking
                  else "fixed" if edit is not None else "ok")
        own = state.ref_texts.get(rid)
        if own is not None:
            current = own
        elif standing:
            current = standing
        elif decision in ("accepted", "applied") and proposed:
            current = state.edit_texts.get(edit.id, proposed) if edit is not None else proposed
        else:
            current = record.get("source", "")
        rows.append({
            "id": rid, "n": record.get("n"), "key": record.get("key", ""), "origin": origin,
            "kind": record.get("kind", ""), "category": record.get("category", ""),
            "source": record.get("source", ""), "proposed": proposed,
            "text": record.get("text", ""), "status": status,
            "edit_id": edit.id if edit is not None else "", "auto": auto,
            "suggest_ids": suggest_ids, "auto_ids": auto_ids,
            "decision": decision, "own": own, "current": current,
            "missing": record.get("missing") or [], "dropped": record.get("dropped", ""),
            "changes": record.get("changes") or [], "sources": record.get("sources") or [],
            "parsed_by": record.get("parsed_by", ""),
            "problems": [p for p in problems if p.get("severity") != "info"],
            "info": [p for p in problems if p.get("severity") == "info"],
            "line": record.get("line"),
        })
    reorder = paper.reorder
    return {
        "recorded": paper.has_reference_records,
        "file": paper.references_file,
        "origin": rows[0]["origin"] if rows else "",
        "rows": rows,
        "counts": {
            "fixed": sum(1 for r in rows if r["status"] == "fixed"),
            "problem": sum(1 for r in rows if r["status"] == "problem"),
            "ok": sum(1 for r in rows if r["status"] == "ok"),
            "undecided": sum(1 for r in rows if r["suggest_ids"]
                             and r["decision"] == "undecided" and r["own"] is None),
        },
        "reorder": _reorder_card(reorder, state) if reorder else None,
        "list_findings": [card for card in findings
                          if card.get("scope") == "reference" and not card.get("ref")],
    }


# ---------------------------------------------------------------------------
# The paper tab: the source as it stands, with each suggestion in place
# ---------------------------------------------------------------------------

def _body_view(paper: Paper) -> dict:
    """The LaTeX source line by line, every change shown where it is.

    Each line is a list of pieces: plain text, or part of an edit with its state
    (``applied``/``reverted`` for automatic corrections, ``accepted``/
    ``rejected``/``undecided`` for suggestions). A line's ``text`` is what it
    says now (undecided suggestions not applied), which is what a hand edit of
    the line replaces. Hand edits are shown on top, as :func:`compose` applies
    them. Line numbers are those of the text as it stands.
    """
    if paper.kind != "latex" or not paper.source:
        return {"editable": False, "lines": []}
    source, state = paper.source, paper.state
    scopes = _Scopes(paper)

    overridden = []
    for record in paper.reference_records:
        text = state.ref_texts.get(ref_id(record))
        if record.get("origin") == "bibitem" and text is not None and record.get("start") is not None:
            overridden.append((record["start"], record["end"], ref_id(record), text))

    events = []
    for edit in (paper.editset.edits if paper.editset else []):
        if any(a <= edit.start and edit.end <= b for a, b, _r, _t in overridden):
            continue
        auto = edit.tier.value == "auto"
        decision = state.auto_decision(edit.id) if auto else state.decision_for(edit.id)
        after = state.edit_texts.get(edit.id, edit.after)
        stands = decision in ("applied", "accepted")
        scope, ref = scopes.of_edit(edit)
        events.append((edit.start, edit.end, {
            "id": edit.id, "state": decision, "auto": auto, "scope": scope, "ref": ref,
            "before": edit.before, "after": after,
        }, after if stands else edit.before))
    for start, end, rid, text in overridden:
        before = source[start:end]
        lead = before[: len(before) - len(before.lstrip())]
        trail = before[len(before.rstrip()):]
        events.append((start, end, {"id": "", "state": "own", "auto": False,
                                    "scope": "reference", "ref": rid, "before": before,
                                    "after": text}, lead + text.strip() + trail))
    events.sort(key=lambda ev: ev[0])

    lines: list[dict] = []
    current = {"segs": [], "orig": 1}

    def new_line(orig: int) -> None:
        nonlocal current
        lines.append(current)
        current = {"segs": [], "orig": orig}

    def put_text(start: int, end: int) -> None:
        position = start
        while position < end:
            newline = source.find("\n", position, end)
            stop = end if newline < 0 else newline
            if stop > position:
                current["segs"].append({"t": source[position:stop]})
            if newline < 0:
                break
            new_line(source.count("\n", 0, newline + 1) + 1)
            position = newline + 1

    position = 0
    for start, end, meta, shown in events:
        if start < position:
            continue
        put_text(position, start)
        pieces = shown.split("\n")
        orig = source.count("\n", 0, start) + 1
        for index, piece in enumerate(pieces):
            if index:
                new_line(orig)
            seg = {"t": piece, **{k: v for k, v in meta.items() if k not in ("before", "after")}}
            if index == 0:
                seg["first"] = True
            if index == len(pieces) - 1:
                seg["last"] = True
                if meta["state"] == "undecided" or meta["state"] == "rejected" or (
                        meta["state"] == "reverted"):
                    seg["proposed"] = meta["after"]
                else:
                    seg["was"] = meta["before"]
            current["segs"].append(seg)
        position = end
    put_text(position, len(source))
    lines.append(current)
    if source.endswith("\n") and not lines[-1]["segs"]:
        lines.pop()

    for number, line in enumerate(lines, start=1):
        line["n"] = number
        line["text"] = "".join(seg["t"] for seg in line["segs"]).rstrip("\r")
        line["mine"] = ""

    texts = [line["text"] for line in lines]
    for manual in state.manual_edits:
        if manual.file:
            continue
        index = manual.line - 1
        if not (0 <= index < len(texts) and texts[index] == manual.before):
            index = next((i for i, t in enumerate(texts) if t == manual.before), -1)
        if index < 0:
            continue
        texts[index] = manual.after
        lines[index].update(text=manual.after, mine=manual.id,
                            was=manual.before, segs=[{"t": manual.after}])
    finding_lines: dict[int, list[str]] = {}
    for finding in paper.report.get("findings", []):
        if isinstance(finding.get("line"), int):
            finding_lines.setdefault(finding["line"], []).append(
                finding_key(finding.get("check_id", ""), finding.get("line"),
                            finding.get("original")))
    for line in lines:
        keys = finding_lines.pop(line["orig"], None)
        if keys:
            line["findings"] = keys

    jumps = []
    for label, pattern in (("Title", r"\\title\s*[\[{]"), ("Authors", r"\\author\s*[\[{]"),
                           ("Abstract", r"\\begin\s*\{abstract\}"),
                           ("Body", r"\\maketitle"),
                           ("References", r"\\begin\s*\{thebibliography\}|\\printbibliography")):
        hit = next((line["n"] for line in lines if re.search(pattern, line["text"])), None)
        if hit:
            jumps.append({"label": label, "line": hit})
    sections = [{"label": plain.readable_title(m.group(2)) or m.group(1), "line": line["n"]}
                for line in lines
                for m in [re.search(r"\\(section|subsection)\*?\s*\{(.*)\}", line["text"])] if m]
    return {"editable": True, "file": paper.source_path.name if paper.source_path else "",
            "lines": lines, "jumps": jumps, "sections": sections[:60]}


# ---------------------------------------------------------------------------
# The editor's panel: JACoW's editorial tags
# ---------------------------------------------------------------------------

def _tags_view(paper: Paper, decisions: list, applied: list, findings: list,
               references: dict) -> dict:
    """The JACoW tags this paper should carry, proposed from what was corrected.

    Only a tag the evidence really is (:data:`src.indico_client.tags.CHECK_TO_TAG`);
    the editor ticks or unticks any of them, and may tick any other code. The
    desk does not write tags to Indico: the editor copies them across.
    """
    from src.indico_client.tags import CHECK_TO_TAG, FAMILIES, SERVICE_OWNED, VOCABULARY

    state = paper.state
    reasons: dict[str, list[str]] = {}

    def add(code: str | None, why: str) -> None:
        if code and code in VOCABULARY and code not in SERVICE_OWNED:
            if why not in reasons.setdefault(code, []):
                reasons[code].append(why)

    for card in applied:
        if card["decision"] == "applied":
            add(CHECK_TO_TAG.get(card["check_id"]), card["heading"])
    for card in decisions:
        if card["decision"] == "accepted":
            add(CHECK_TO_TAG.get(card["check_id"]), card["heading"])
    for row in references["rows"]:
        changed = row["own"] is not None or row["decision"] in ("accepted", "applied")
        if not changed:
            continue
        add("FC03" if row["origin"] == "bib" else "TC06",
            "reference entries corrected" if row["origin"] == "bib" else "references reformatted")
        if row["sources"]:
            add("TC14", "reference details added from " + ", ".join(row["sources"][:2]))
    for card in findings:
        if card["owner"] == plain.AUTHOR and card["severity"] in ("error", "warning") \
                and not card["handled"]:
            add(CHECK_TO_TAG.get(card["check_id"]), card["heading"])
    ta = state.title_authors
    if ta.applied_at:
        add("TC01", "title or author list corrected against Indico")
    if any(note.for_author and not note.resolved for note in state.editor_notes):
        add("MP04", "your notes to the author")
    order = list(VOCABULARY)
    chosen = {code for code in reasons if state.tags.get(code, True)}
    chosen |= {code for code, on in state.tags.items() if on and code in VOCABULARY}
    return {
        "families": FAMILIES,
        "vocabulary": [{"code": t.code, "title": t.title, "colour": t.colour,
                        "family": t.family} for t in VOCABULARY.values()
                       if t.code not in SERVICE_OWNED],
        "proposed": reasons,
        "chosen": sorted(chosen, key=order.index),
        "explicit": dict(state.tags),
    }


# ---------------------------------------------------------------------------
# The PDF beside the source
# ---------------------------------------------------------------------------

def preview_name(paper: Paper) -> str:
    return f"{paper.paper_id}_preview.pdf"


def _pdf_view(paper: Paper) -> dict:
    """PDFs the paper tab can show, newest version of the paper first."""
    choices = []
    for name, label in ((preview_name(paper), "Your version, as it stands"),
                        (f"{paper.paper_id}_final.pdf", "Your reviewed paper"),
                        (f"{paper.paper_id}_edited.pdf", "With the automatic corrections")):
        path = paper.out_dir / name
        if path.exists():
            choices.append({"name": name, "label": label,
                            "at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
                            .strftime("%Y-%m-%dT%H:%M:%SZ")})
    pdf_dir = paper.folder / "PDF"
    for pdf in (sorted(pdf_dir.glob("*.pdf"))[:1] if pdf_dir.is_dir() else []):
        choices.append({"name": f"../PDF/{pdf.name}", "label": "As the author submitted it",
                        "at": ""})
    if not any(c["name"].startswith("../PDF/") for c in choices):
        # A paper downloaded from Indico keeps the author's PDF beside the source.
        sources = paper.folder / "Source_Files"
        pdfs = sorted(sources.glob("*.pdf")) if sources.is_dir() else []
        named = [p for p in pdfs if p.stem.upper() == paper.paper_id.upper()]
        for pdf in (named or pdfs)[:1]:
            choices.append({"name": f"../Source_Files/{pdf.name}",
                            "label": "As the author submitted it", "at": ""})
    return {"choices": choices, "can_compile": paper.kind == "latex" and bool(paper.source)}
