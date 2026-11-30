"""The letter back to the author, composed from the decisions and notes."""

from __future__ import annotations

import logging

from src.desk import plain
from src.desk.paper import Paper, shorten
from src.desk.state import (
    finding_key,
)

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# The letter back to the author
# ---------------------------------------------------------------------------

def letter_text(paper: Paper) -> str:
    """Compose a letter the editor can send, from the decisions and notes.

    Pre-screening usually ends in a note back to the author, so the desk writes
    the first draft. Two rules keep it sendable without editing:

    * it uses the author-facing phrasing from :mod:`src.desk.plain`, never the
      raw check message — "Please include the missing image file" rather than
      "\\includegraphics{f}: image file not found in the submission";
    * only errors and warnings reach it. An informational note is for the
      record, and putting one in front of an author asks them to act on
      something that does not need acting on.
    """
    state = paper.state
    lines: list[str] = ["Dear author,", ""]

    title = plain.readable_title(paper.report.get("title") or "")
    opening = f"Thank you for your submission {paper.paper_id}"
    if title and title != paper.paper_id:
        opening += f", \u201c{' '.join(title.split())}\u201d"
    lines.append(opening + ". It has been pre-screened for the proceedings.")
    lines.append("")

    # What was corrected for them, phrased as things rather than check names.
    corrected: list[str] = []
    seen: set[str] = set()

    def _note_fixed(check_id: str) -> None:
        phrase = plain.explain(check_id).fixed_phrase()
        if phrase and phrase not in seen:
            seen.add(phrase)
            corrected.append(phrase)

    for edit in paper.auto_edits:
        if state.auto_decision(edit.id) == "applied":
            _note_fixed(edit.check_id)
    for edit in paper.suggested_edits:
        if state.decision_for(edit.id) == "accepted":
            _note_fixed(edit.check_id)
    if paper.reorder and state.decision_for(paper.reorder.get("id", "R1")) == "accepted":
        _note_fixed("REF-NUM-02")
    ta = state.title_authors
    if ta.applied_at:
        sent = (ta.sent_at or "")[:10]
        if ta.plan.get("title"):
            # Indico is changed by hand: claim it only once the editor has ticked it off.
            done = ta.indico_done.get("title")
            corrected.append("the title in Indico, which "
                             + ("now matches" if done else "is being changed to match")
                             + " your paper's" + (f", as we wrote on {sent}" if sent else ""))
        if ta.plan.get("add_to_paper") or ta.plan.get("add_to_indico"):
            corrected.append("the author list, which is now the combined list from your "
                             "paper and Indico" + (f", as we wrote on {sent}" if sent else ""))

    if corrected:
        lines.append(
            "The following have been corrected for you, so there is nothing for "
            "you to do about them:"
        )
        lines.append("")
        for item in corrected:
            lines.append(f"  - {item}")
        lines.append("")

    # What only they can fix.
    author_items: list[str] = []
    for finding in paper.report.get("findings", []):
        check_id = finding.get("check_id", "")
        severity = finding.get("severity", "info")
        if plain.owner(check_id, severity) != plain.AUTHOR:
            continue
        if severity == "info":
            continue
        key = finding_key(check_id, finding.get("line"), finding.get("original"))
        if state.handled.get(key):
            continue

        explanation = plain.explain(check_id)
        item = f"  - {explanation.ask_phrase()}"
        where = []
        if finding.get("line"):
            where.append(f"line {finding['line']}")
        if finding.get("original"):
            where.append(shorten(finding["original"], 90))
        if where:
            item += f"\n      ({'; '.join(where)})"
        note = state.finding_notes.get(key, "")
        if note:
            item += f"\n      Editor's note: {note}"
        author_items.append(item)

    for note in state.editor_notes:
        if not note.for_author or note.resolved:
            continue
        where = f" ({note.where})" if note.where else ""
        author_items.append(f"  - {note.text}{where}")

    if author_items:
        lines.append("Please attend to the following and resubmit:")
        lines.append("")
        lines.extend(author_items)
        lines.append("")
    else:
        lines.append("Nothing further is needed from you. Thank you.")
        lines.append("")

    if state.paper_note:
        lines.append(state.paper_note)
        lines.append("")

    lines.append("With thanks,")
    lines.append(state.editor or "The editorial team")
    return "\n".join(lines)
