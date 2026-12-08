"""Study mode: a conference the editors have finished, opened to improve the tool.

``aiagent study NAPAC2025`` opens the desk on the conference's workspace
(:mod:`src.corpus.workspace`): every paper as its author sent it, prepared by
the tool, beside what the editors made of it. Nothing here talks to Indico,
claims a paper or writes to the download.

Two things the production desk does not have:

* **The editors' version of each paper** (:func:`compare`): every suggestion
  the tool makes, marked as the editors made it too, did something else with
  that text, or left it; the corrections the editors made that nothing
  proposed; their tags beside the tags the tool would propose.
* **The measurement over the conference** (:func:`measure`): the same, added up
  per check and per part of the paper over every prepared paper — what
  ``aiagent tools corpus-score`` prints, from the papers as they are prepared
  here (it does not prepare them again).

"Not made by the editors" is never "wrong": editors are strict about front
matter and references and vary in running text (:mod:`src.corpus.zones`).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from src.corpus import workspace as workspace_module
from src.corpus.zones import STRICTNESS, zone_of_check, zone_of_hunk

log = logging.getLogger(__name__)

SCORE_FILE = "study_score.json"
#: Tags no check could propose: QA's verdict, and Indico's own bookkeeping.
_NOT_EVIDENCE = ("QA", "MP00")


@dataclass
class Study:
    """The conference a study desk is open on."""

    conference: Path
    workspace: Path

    def view(self) -> dict:
        score = last_score(self.workspace)
        return {
            "conference": self.conference.name,
            "conference_path": str(self.conference),
            "workspace": str(self.workspace),
            "measured_at": score.get("measured_at") if score else "",
        }


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _code(folder: Path) -> str:
    """``<workspace>/<CODE>/original`` -> ``CODE``."""
    folder = Path(folder)
    return folder.parent.name if folder.name == "original" else folder.name


def entries(workspace: Path) -> dict:
    """Every paper of the workspace, by code (src.corpus.index entries)."""
    from src.corpus.index import load

    return {entry.code: entry for entry in load(workspace).papers}


def editors_tags(entry) -> list[str]:
    return [t for t in entry.tags if not t.startswith(_NOT_EVIDENCE)]


def tool_tags(folder: Path) -> list[str]:
    """The tags the tool would propose if every one of its suggestions stood."""
    from src.corpus.score import prepared_proposals
    from src.indico_client.tags import CHECK_TO_TAG, SERVICE_OWNED

    found = {proposal.check_id for _id, proposal in prepared_proposals(folder)}
    try:
        report = json.loads((Path(folder) / "aiagent_prescreen" / "report.json")
                            .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {}
    for finding in report.get("findings", []):
        if finding.get("severity") in ("error", "warning"):
            found.add(finding.get("check_id", ""))
    tags = {CHECK_TO_TAG.get(check) for check in found}
    return sorted(t for t in tags if t and t not in SERVICE_OWNED)


# ---------------------------------------------------------------------------
# One paper
# ---------------------------------------------------------------------------

def compare(folder: Path, entry=None) -> dict:
    """The tool's suggestions on one paper beside what the editors did."""
    from src.corpus.diff import diff_paper
    from src.corpus.score import match, prepared_proposals

    folder = Path(folder)
    code = _code(folder)
    if entry is None:
        entry = entries(folder.parent.parent).get(code)
    if entry is None:
        return {"available": False, "note": "This paper is not in the conference's index."}
    usable, reason = entry.usability()
    result = {
        "available": usable,
        "note": "" if usable else f"Nothing to compare with: {reason}.",
        "editor": entry.editor,
        "editors_tags": editors_tags(entry),
        "tool_tags": tool_tags(folder),
        "suggestions": [],
        "missed": [],
        "editors_pdf": editors_pdf(folder),
    }
    if not usable:
        return result
    diff = diff_paper(entry)
    explained: set[int] = set()
    counts = {"confirmed": 0, "contradicted": 0, "unconfirmed": 0}
    for edit_id, proposal in prepared_proposals(folder, code):
        judged = match(proposal, diff.hunks)
        verdict = ("contradicted" if judged.contradicted
                   else "confirmed" if judged.confirmed else "unconfirmed")
        counts[verdict] += 1
        if judged.hunk is not None:
            explained.add(judged.hunk)
        result["suggestions"].append({
            "id": edit_id, "check_id": proposal.check_id, "tier": proposal.tier,
            "zone": zone_of_check(proposal.check_id),
            "before": proposal.before[:300], "after": proposal.after[:300],
            "verdict": verdict, "how": judged.how, "editors_did": judged.editors_did,
        })
    for index, hunk in enumerate(diff.hunks):
        if index in explained or hunk.large:
            continue
        result["missed"].append({"zone": zone_of_hunk(hunk), "before": hunk.before[:200],
                                 "after": hunk.after[:200], "context": hunk.context[:200]})
    result["counts"] = dict(counts, editors_changes=len(diff.small),
                            explained=len([i for i in explained
                                           if i < len(diff.hunks) and not diff.hunks[i].large]))
    result["note"] = diff.note
    return result


def editors_pdf(folder: Path) -> str:
    """The name of the editors' final PDF of this paper, or ``""``."""
    current = Path(folder).parent / "current" / "Source_Files"
    if not current.is_dir():
        return ""
    pdfs = sorted(current.glob("*.pdf"))
    code = _code(folder)
    named = [p for p in pdfs if p.stem.upper() == code.upper()]
    chosen = (named or pdfs)[:1]
    return chosen[0].name if chosen else ""


def editors_pdf_path(folder: Path, name: str) -> Path:
    """The editors' PDF *name* of the paper at *folder*; refuses anything else."""
    current = (Path(folder).parent / "current" / "Source_Files").resolve()
    target = (current / name).resolve()
    if target.parent != current or target.suffix.lower() != ".pdf" or not target.is_file():
        raise ValueError("that is not the editors' PDF of this paper")
    return target


# ---------------------------------------------------------------------------
# The conference
# ---------------------------------------------------------------------------

def measure(workspace: Path, progress=None) -> dict:
    """Every prepared paper against the editors, added up; written to ``study_score.json``."""
    from src.corpus.diff import diff_paper
    from src.corpus.score import (
        PaperScore, by_check, by_editor, by_zone, match, missed_signatures,
        prepared_proposals, totals,
    )

    workspace = Path(workspace)
    papers = [e for e in entries(workspace).values() if e.usability()[0]]
    prepared = [e for e in papers
                if (e.original.folder.parent / "aiagent_prescreen" / "report.json").is_file()]
    scores: list[PaperScore] = []
    diffs = []
    for done, entry in enumerate(prepared, start=1):
        diff = diff_paper(entry)
        score = PaperScore(paper=entry.code, source=entry.kind, hunks=diff.hunks)
        try:
            for _id, proposal in prepared_proposals(entry.original.folder.parent, entry.code):
                judged = match(proposal, diff.hunks)
                score.judged.append(judged)
                if judged.hunk is not None:
                    score.explained.add(judged.hunk)
        except Exception as exc:  # noqa: BLE001 — one unreadable paper must not stop it
            log.warning("could not score %s", entry.code, exc_info=True)
            score.error = f"{type(exc).__name__}: {exc}"
        scores.append(score)
        diffs.append(diff)
        if progress:
            progress(done=done, total=len(prepared), current=entry.code)
    result = {
        "measured_at": _now(),
        "pairs": len(papers),
        "prepared": len(prepared),
        "totals": totals(scores),
        "zones": [{"zone": z.zone, "strictness": STRICTNESS.get(z.zone, ""),
                   "proposals": z.proposals, "confirmed": z.confirmed,
                   "contradicted": z.contradicted, "rate": round(z.rate, 3),
                   "corrections": z.corrections, "explained": z.explained,
                   "recall": round(z.recall, 3)} for z in by_zone(scores)],
        "checks": [{"check_id": c.check_id, "zone": c.zone, "tier": c.tier,
                    "proposals": c.proposals, "confirmed": c.confirmed,
                    "contradicted": c.contradicted, "rate": round(c.rate, 3),
                    "papers": len(c.papers), "verdict": c.verdict,
                    "examples": c.examples} for c in by_check(scores)],
        "missed": [{"signature": s, "times": n} for s, n in missed_signatures(scores, top=25)],
        "editors": [{"editor": e.editor, "papers": e.papers, "per_paper": round(e.per_paper, 1)}
                    for e in by_editor(prepared, diffs) if e.papers >= 3],
        "failed": [{"paper": s.paper, "error": s.error} for s in scores if s.error],
    }
    path = workspace / SCORE_FILE
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return result


def last_score(workspace: Path) -> dict | None:
    try:
        data = json.loads((Path(workspace) / SCORE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def open_study(path: Path) -> tuple[Study, workspace_module.Prepared]:
    """The workspace of the conference (or workspace) at *path*, brought up to date."""
    conference, _workspace = workspace_module.resolve(path)
    report = workspace_module.ensure(conference)
    return Study(conference=report.conference, workspace=report.workspace), report


__all__ = ["SCORE_FILE", "Study", "compare", "editors_pdf", "editors_pdf_path", "entries",
           "last_score", "measure", "open_study", "tool_tags"]
