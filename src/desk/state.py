"""Review state: what the editor decided, noted and changed, per paper.

Everything an editor does at the desk lands in one file per submission,
``aiagent_prescreen/review_state.json``. That file is the record: it survives
closing the browser, re-running the screen, moving the folder, and having a
second editor pick the paper up. Nothing lives only in a browser tab.

Three kinds of editor input are tracked, deliberately kept distinct:

**Decisions** — accept or reject one of the agent's suggestions. Stored by edit
id, so re-screening a paper keeps the decisions whose text has not changed.

**Notes** — free text attached to a suggestion, to a finding, or to the paper
as a whole. Notes are how an editor records *why* they rejected something,
which is the part a colleague picking the paper up later actually needs.

**The editor's own work** — issues they spotted that the agent missed, and
edits they made by hand. A hand edit is stored as a line replacement against
the text the editor was looking at, so it is as reversible and as reviewable as
anything the agent proposed.
"""

from __future__ import annotations

import logging
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from src.desk import claim as claim_module
from src.desk import files, plain
from src.checks.title_authors import IndicoRecord
from src.desk.indico import Assignment, Conference

log = logging.getLogger(__name__)

STATE_FILENAME = "review_state.json"

#: What the editor did to an automatic correction, when they did anything.
REVERTED = "reverted"

SEVERITY_CHOICES = ("must_fix", "worth_a_look", "note")
SEVERITY_TO_REPORT = {
    "must_fix": "error",
    "worth_a_look": "warning",
    "note": "info",
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def finding_key(check_id: str, line: int | None, original: str | None) -> str:
    """A stable id for a finding, which the report format does not give them.

    Built from the check, the line and a digest of the flagged text, so it
    survives a re-screen as long as the underlying problem is still there — an
    editor who ticked something off does not get it back for free.
    """
    digest = hashlib.sha256((original or "").encode("utf-8")).hexdigest()[:8]
    return f"{check_id}:{line if line is not None else '-'}:{digest}"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class EditorNote(BaseModel):
    """Something the editor spotted that the agent did not."""

    id: str = ""
    text: str
    where: str = ""                 # "reference 4", "Figure 2 caption", "page 3"
    severity: str = "worth_a_look"
    for_author: bool = True         # include it in the letter back to the author
    created_at: str = Field(default_factory=_now)
    resolved: bool = False

    @property
    def report_severity(self) -> str:
        return SEVERITY_TO_REPORT.get(self.severity, "warning")


class ManualEdit(BaseModel):
    """A line the editor rewrote by hand."""

    id: str = ""
    line: int
    before: str
    after: str
    note: str = ""
    #: The file of the editing version (``Editing_Files/``) the line is in;
    #: empty for the paper's main .tex.
    file: str = ""
    created_at: str = Field(default_factory=_now)

    @property
    def summary(self) -> str:
        def _short(text: str, width: int = 70) -> str:
            flat = " ".join(text.split())
            return flat if len(flat) <= width else flat[: width - 1] + "…"
        return f"{_short(self.before)} → {_short(self.after)}"


class TitleAuthorState(BaseModel):
    """The title and author check on one paper: the email, the wait, the change.

    ``plan`` is what the email promised, frozen when the editor sent it, so the
    change made 48 hours later is the one the author was told about even if
    Indico or the paper has been refreshed since.
    """

    plan: dict = Field(default_factory=dict)
    sent_at: str = ""
    deadline: str = ""                     # never earlier than the one in the email
    reply: str = ""                        # "" | agreed | declined
    reply_at: str = ""
    applied_at: str = ""
    email_override: str = ""
    indico_done: dict[str, bool] = Field(default_factory=dict)   # checklist ticks


class QAState(BaseModel):
    """The second look at an edited paper: passed, or failed and back to editing.

    ``status`` is the latest verdict on the paper as it stands: "" until an
    editor has done its QA (and again after a re-edit), then ``passed`` or
    ``failed``. Every verdict is also kept in ``history``.
    """

    status: str = ""                       # "" | passed | failed
    by: str = ""
    at: str = ""
    note: str = ""                         # what to fix, for the editor who re-edits it
    history: list[dict] = Field(default_factory=list)   # {status, by, at, note}


class HoldState(BaseModel):
    """A paper set aside while the editor waits for the author.

    The editor keeps the paper (its claim stays): setting it aside only takes it
    off their list of papers to work on now, until the author answers or
    ``until`` passes. ``since`` is empty when the paper is not set aside.
    """

    since: str = ""
    until: str = ""                        # the deadline in the email, if there is one
    reason: str = ""
    by: str = ""


class ReviewState(BaseModel):
    """One editor's work on one paper."""

    schema_version: int = 1
    paper_id: str = ""
    status: str = "new"                    # new | in_review | done | needs_author
    editor: str = ""
    decisions: dict[str, str] = Field(default_factory=dict)   # edit id -> accepted/rejected
    edit_notes: dict[str, str] = Field(default_factory=dict)  # edit id -> note
    handled: dict[str, bool] = Field(default_factory=dict)     # finding key -> ticked off
    finding_notes: dict[str, str] = Field(default_factory=dict)
    editor_notes: list[EditorNote] = Field(default_factory=list)
    manual_edits: list[ManualEdit] = Field(default_factory=list)
    paper_note: str = ""                   # a note about the paper as a whole
    letter_override: str = ""              # an edited author letter, if any
    title_authors: TitleAuthorState = Field(default_factory=TitleAuthorState)
    qa: QAState = Field(default_factory=QAState)
    # The editor's own wording for a suggestion (edit id -> text): the suggestion
    # accepted as they changed it.
    edit_texts: dict[str, str] = Field(default_factory=dict)
    # The editor's own text for a whole reference (reference id -> text): a
    # \\bibitem body, a Word reference, or a .bib entry. It replaces the
    # reference, whatever was suggested for it.
    ref_texts: dict[str, str] = Field(default_factory=dict)
    # JACoW editorial tags the editor ticked (True) or unticked (False) against
    # what the desk proposes.
    tags: dict[str, bool] = Field(default_factory=dict)
    hold: HoldState = Field(default_factory=HoldState)
    # Each time the paper was prepared again: {at, kept, dropped: [decisions whose
    # suggestion no longer exists]} (src.desk.reprepare).
    reprepared: list[dict] = Field(default_factory=list)
    # Everyone whose editing reached the chief's desk ({id: Indico user id,
    # name}): none of them may do the paper's QA.
    edited_by: list[dict] = Field(default_factory=list)
    opened_at: str = ""
    updated_at: str = ""
    closed_at: str = ""

    # -- persistence ----------------------------------------------------
    @classmethod
    def path_for(cls, folder: Path) -> Path:
        return folder / "aiagent_prescreen" / STATE_FILENAME

    @classmethod
    def load(cls, folder: Path) -> "ReviewState":
        path = cls.path_for(folder)
        # Read more than once before calling a file broken. Every desk now
        # writes it whole (see ``save``), but on a network share a read can
        # still fail for a moment — and "broken" means "start from nothing",
        # which the next save would make permanent.
        text = ""
        for attempt in range(3):
            if not path.exists():
                return cls()
            try:
                text = path.read_text(encoding="utf-8")
                return cls.model_validate_json(text)
            except (OSError, ValueError):   # retried, then set aside below
                if attempt < 2:
                    time.sleep(0.1)
                else:
                    log.error("%s is broken: set aside as .json.broken, and the "
                              "paper starts with no decisions", path, exc_info=True)
        # A corrupt state file must not lock a paper: keep a copy, start afresh.
        try:
            files.write_text(path.with_suffix(".json.broken"), text)
        except OSError:
            pass
        return cls()

    def save(self, folder: Path) -> Path:
        path = self.path_for(folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.updated_at = _now()
        if not self.opened_at:
            self.opened_at = self.updated_at
        # Written whole, so a desk reading it over the network never sees half.
        files.write_text(path, self.model_dump_json(indent=2))
        return path

    # -- mutation -------------------------------------------------------
    def touch(self) -> None:
        if self.status == "new":
            self.status = "in_review"

    def decide(self, edit_id: str, decision: str) -> None:
        if decision == "undecided":
            self.decisions.pop(edit_id, None)
        else:
            self.decisions[edit_id] = decision
        if decision != "accepted":
            self.edit_texts.pop(edit_id, None)
        self.touch()

    def set_edit_text(self, edit_id: str, text: str | None) -> None:
        """Accept a suggestion in the editor's own wording (None: their wording dropped)."""
        if text is None:
            self.edit_texts.pop(edit_id, None)
        else:
            self.edit_texts[edit_id] = text
            self.decisions[edit_id] = "accepted"
        self.touch()

    def set_ref_text(self, ref_id: str, text: str | None) -> None:
        if text is None:
            self.ref_texts.pop(ref_id, None)
        else:
            self.ref_texts[ref_id] = text
        self.touch()

    def set_edit_note(self, edit_id: str, note: str) -> None:
        if note.strip():
            self.edit_notes[edit_id] = note.strip()
        else:
            self.edit_notes.pop(edit_id, None)
        self.touch()

    def set_handled(self, key: str, value: bool) -> None:
        if value:
            self.handled[key] = True
        else:
            self.handled.pop(key, None)
        self.touch()

    def set_finding_note(self, key: str, note: str) -> None:
        if note.strip():
            self.finding_notes[key] = note.strip()
        else:
            self.finding_notes.pop(key, None)
        self.touch()

    def add_note(self, note: EditorNote) -> EditorNote:
        note.id = self._next_id("N", [n.id for n in self.editor_notes])
        self.editor_notes.append(note)
        self.touch()
        return note

    def remove_note(self, note_id: str) -> bool:
        before = len(self.editor_notes)
        self.editor_notes = [n for n in self.editor_notes if n.id != note_id]
        self.touch()
        return len(self.editor_notes) != before

    def add_manual_edit(self, edit: ManualEdit) -> ManualEdit:
        edit.id = self._next_id("M", [e.id for e in self.manual_edits])
        self.manual_edits.append(edit)
        self.touch()
        return edit

    def remove_manual_edit(self, edit_id: str) -> bool:
        before = len(self.manual_edits)
        self.manual_edits = [e for e in self.manual_edits if e.id != edit_id]
        self.touch()
        return len(self.manual_edits) != before

    @staticmethod
    def _next_id(prefix: str, existing: list[str]) -> str:
        numbers = [
            int(match.group(1))
            for value in existing
            if (match := re.match(rf"^{prefix}(\d+)$", value or ""))
        ]
        return f"{prefix}{max(numbers, default=0) + 1:03d}"

    # -- queries --------------------------------------------------------
    def decision_for(self, edit_id: str) -> str:
        return self.decisions.get(edit_id, "undecided")

    def auto_decision(self, edit_id: str) -> str:
        """``"applied"`` or ``"reverted"``, for a correction made automatically.

        The default is "applied", which is the whole point of the automatic
        tier: the editor is not asked. But "not asked" must not mean "not
        allowed" — an automatic correction the editor disagrees with has to be
        as reversible as anything else, or the tier is a trap. Stored under a
        value of its own rather than reusing ``rejected``, so a reverted
        automatic correction is never miscounted as a suggestion the editor
        turned down.
        """
        return REVERTED if self.decisions.get(edit_id) == REVERTED else "applied"

    def reverted_ids(self, auto_ids: list[str]) -> list[str]:
        return [i for i in auto_ids if self.decisions.get(i) == REVERTED]

    def accepted_ids(self, suggested_ids: list[str], auto_ids: list[str]) -> list[str]:
        """Automatic edits still standing, plus the suggestions the editor accepted."""
        return [i for i in auto_ids if self.decisions.get(i) != REVERTED] + [
            edit_id for edit_id in suggested_ids
            if self.decisions.get(edit_id) == "accepted"
        ]

    def undecided_count(self, suggested_ids: list[str]) -> int:
        return sum(1 for i in suggested_ids if i not in self.decisions)

    @property
    def status_word(self) -> str:
        return plain.status_word(self.status)


# ---------------------------------------------------------------------------
# The worklist
#: Where a paper is in the work, and what an editor may take it for.
#:   unprepared      the agent has not read it yet: nobody can take it
#:   to_edit         not edited yet (new, or started and not finished)
#:   waiting_author  sent back to the author; can be taken to edit again
#:   to_reedit       QA failed: to edit again, with the QA note
#:   to_qa           edited, waiting for its QA
#:   qa_passed       edited and QA passed: nothing left to do
TAKE_FOR = {"to_edit": "edit", "waiting_author": "edit", "to_reedit": "edit",
            "to_qa": "qa"}


def stage_of(state: "ReviewState", *, prepared: bool = True) -> str:
    if not prepared:
        return "unprepared"
    if state.status == "done":
        return "qa_passed" if state.qa.status == "passed" else "to_qa"
    if state.status == "needs_author":
        return "waiting_author"
    return "to_reedit" if state.qa.status == "failed" else "to_edit"


#: What a send that changes nothing of these leaves as it was: bookkeeping,
#: not editing.
NOT_WORK = {"schema_version", "paper_id", "editor", "edited_by", "qa",
            "opened_at", "updated_at", "closed_at", "reprepared"}


def work_of(state: "ReviewState") -> dict:
    """The editing in a review state, to tell whether a send changed any."""
    return state.model_dump(exclude=NOT_WORK)


def has_edited(state: "ReviewState", indico_id: int | None, name: str) -> bool:
    """Whether this editor edited the paper, so someone else must QA it.

    Known by Indico user id, else by name; a paper edited before editors were
    recorded falls back to its editor's name.
    """
    from src.desk.indico import same_person

    for entry in state.edited_by:
        if indico_id and entry.get("id") == indico_id:
            return True
        if name and same_person(str(entry.get("name") or ""), name):
            return True
    return not state.edited_by and bool(name) and same_person(state.editor, name)


def hold_view(state: "ReviewState") -> dict | None:
    """A paper set aside for the author: since when, until when, and whether that passed."""
    hold = state.hold
    if not hold.since:
        return None
    until = None
    try:
        until = datetime.fromisoformat(hold.until) if hold.until else None
    except ValueError:
        until = None
    over = bool(until and datetime.now(timezone.utc) >= until.astimezone(timezone.utc))
    until_text = ""
    if until:
        u = until.astimezone(timezone.utc)
        until_text = f"{u:%a} {u.day} {u:%b %H:%M} UTC"
    return {"since": hold.since, "until": hold.until, "until_text": until_text,
            "over": over, "reason": hold.reason, "by": hold.by}


def qa_view(state: "ReviewState") -> dict:
    qa = state.qa
    return {"status": qa.status, "by": qa.by, "at": qa.at, "note": qa.note,
            "rounds": len(qa.history)}


# ---------------------------------------------------------------------------

class PaperRow(BaseModel):
    """One line in the worklist."""

    folder: str
    name: str
    paper_id: str
    title: str = ""
    kind: str = "latex"              # latex | word | unknown
    screened: bool = False
    status: str = "new"
    status_word: str = "Not started"
    editor: str = ""
    applied: int = 0
    to_decide: int = 0
    decided: int = 0
    must_fix: int = 0
    worth_a_look: int = 0
    my_notes: int = 0
    my_edits: int = 0
    build: str = ""
    updated_at: str = ""
    indico: Assignment | None = None  # who holds it in Indico, for a pulled conference
    title_authors: dict | None = None   # the title and author check, for a pulled conference
    claim: dict | None = None           # which desk is editing it now, if any
    stage: str = "unprepared"           # see stage_of
    qa: dict | None = None              # see qa_view
    hold: dict | None = None            # set aside for the author: see hold_view
    outdated: bool = False              # prepared by an older version of the preparation

    @property
    def progress(self) -> float:
        total = self.to_decide + self.decided
        return 1.0 if total == 0 else self.decided / total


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


#: A conference downloaded from Indico (``aiagent download``, or the chief's
#: desk) puts two revisions under each paper:
#: ``<CODE>/original`` is what the author submitted and ``<CODE>/current`` is
#: what the editors made of it. The desk reviews the author's, which is the one
#: an editor would actually be handed.
PULLED_MARKER = "index.json"
AUTHOR_REVISION = "original"


def is_pulled_conference(root: Path) -> bool:
    return (root / PULLED_MARKER).is_file() and any(
        (child / AUTHOR_REVISION).is_dir()
        for child in root.iterdir() if child.is_dir())


def submission_folders(root: Path) -> list[Path]:
    """Submission folders under *root*, or *root* itself if it is one.

    Understands two layouts. The ordinary one is a folder of submissions, each
    holding ``Source_Files``. The other is a conference pulled from Indico for
    measurement, where each paper holds two revisions — without this the desk
    found nothing at all in a pulled folder, because a paper directory there
    contains no source of its own.
    """
    from src.workflow.prescreen import detect_source_format

    if detect_source_format(root) != "unknown":
        return [root]

    if is_pulled_conference(root):
        return [
            child / AUTHOR_REVISION
            for child in sorted(root.iterdir())
            if child.is_dir()
            and detect_source_format(child / AUTHOR_REVISION) != "unknown"
        ]

    return [
        child for child in sorted(root.iterdir())
        if child.is_dir() and detect_source_format(child) != "unknown"
    ]


def describe(folder: Path, *, indico: Assignment | None = None,
             record: IndicoRecord | None = None, desk_id: str = "") -> PaperRow:
    """Build a worklist row for one submission folder.

    *desk_id* is the desk asking, so a claim reads as "you" or as a colleague.
    """
    from src.desk import title_check
    from src.workflow.prescreen import detect_source_format

    out_dir = folder / "aiagent_prescreen"
    report = _read_json(out_dir / "report.json")
    state = ReviewState.load(folder)

    kind = detect_source_format(folder)
    paper_id = report.get("paper_id") or state.paper_id or _guess_paper_id(folder)

    row = PaperRow(
        folder=str(folder),
        name=submission_name(folder),
        paper_id=paper_id,
        title=plain.readable_title(report.get("title", "")),
        kind=kind,
        screened=bool(report),
        status=state.status,
        status_word=state.status_word,
        editor=state.editor,
        my_notes=len([n for n in state.editor_notes if not n.resolved]),
        my_edits=len(state.manual_edits),
        build=report.get("build", ""),
        updated_at=state.updated_at,
        indico=indico,
        claim=claim_module.view(folder, desk_id),
        title_authors=title_check.summary(
            title_check.front_for(folder, report) if record and report else None,
            state, record),
        stage=stage_of(state, prepared=bool(report)),
        qa=qa_view(state),
        hold=hold_view(state),
    )

    if not report:
        row.status_word = "Not prepared yet"
        return row

    from src.workflow.prescreen import preparation_build

    row.outdated = report.get("prepared_by") != preparation_build()
    findings = report.get("findings", [])
    row.must_fix = sum(1 for f in findings if f.get("severity") == "error")
    row.worth_a_look = sum(1 for f in findings if f.get("severity") == "warning")

    edits = report.get("summary", {}).get("edits", {})
    row.applied = edits.get("applied_automatically", 0)

    suggested = _suggested_ids(out_dir)
    row.decided = sum(1 for i in suggested if i in state.decisions)
    row.to_decide = len(suggested) - row.decided
    return row


def submission_name(folder: Path) -> str:
    """What to call this submission in the worklist.

    In a pulled conference the folder itself is called "original", which would
    give every row in the list the same name.
    """
    if folder.name == AUTHOR_REVISION and folder.parent != folder:
        return folder.parent.name
    return folder.name


def _guess_paper_id(folder: Path) -> str:
    match = re.match(r"^([A-Za-z0-9]+)", submission_name(folder))
    return match.group(1) if match else folder.name


def _suggested_ids(out_dir: Path) -> list[str]:
    """Ids of everything awaiting a decision: span suggestions plus structural."""
    ids: list[str] = []
    for name in ("edits.json", "edits_bib.json", "edits_grammar.json"):
        edits = _read_json(out_dir / name)
        ids += [
            bib_id(e.get("id", "")) if name == "edits_bib.json" else e.get("id", "")
            for e in edits.get("edits", [])
            if e.get("tier") == "suggest"
        ]
    structural = _read_json(out_dir / "structural.json")
    reorder = structural.get("reorder")
    if reorder and reorder.get("desired_order") and (
        reorder.get("desired_order") != reorder.get("current_order")
    ):
        ids.append(reorder.get("id", "R1"))
    return [i for i in ids if i]


def bib_id(edit_id: str) -> str:
    """A .bib edit's id on the desk: ``B…``, never the ``E…`` of a .tex edit.

    Papers prepared before .bib edits had ids of their own numbered them ``E…``.
    """
    return "B" + edit_id[1:] if edit_id.startswith("E") else edit_id


def worklist(root: Path, *, me: str = "", desk_id: str = "") -> list[PaperRow]:
    """Every submission under *root*.

    *me* is the name typed at the top of the desk, matched against Indico's
    editors; *desk_id* is the desk asking, matched against claims.
    """
    conference = Conference.open(root) if is_pulled_conference(root) else None
    return [
        describe(folder,
                 indico=conference.assignment(folder, me=me) if conference else None,
                 record=conference.record(folder) if conference else None,
                 desk_id=desk_id)
        for folder in submission_folders(root)
    ]
