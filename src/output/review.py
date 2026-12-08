"""Every edit on its own: per-edit patches and a git history.

What this replaces
------------------
The previous output offered an editor exactly one artifact they could use:
``<ID>_edited.tex``, containing every change at once.  ``changes.html`` rendered
Accept and Reject buttons, but the decisions went to ``localStorage`` and could
only be downloaded as a JSON file that no code read.  So the real choice was
*take all of it or none of it*, and one bad edit among twenty meant discarding
the file and hand-editing.

What an editor gets now
-----------------------
``<ID>_edited.tex``
    The source with **only the AUTO tier** applied — the changes that are
    mechanically safe and need no review.  Adoptable wholesale, sight unseen.
``edits/E0NN.patch``
    Every edit as a standalone unified diff, applicable on its own with
    ``git apply`` or ``patch``.
``history/``
    A real git repository: the original as the first commit, then one commit
    per edit.  ``git log -p``, ``git revert <sha>`` and any diff tool the editor
    already uses work immediately.
``edits.json``
    The machine-readable :class:`~src.edits.EditSet`, which the review desk
    reads: decisions are made there (``aiagent serve`` / ``join`` / ``study``).
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from pathlib import Path

from src.edits import EditSet

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Per-edit patches
# ---------------------------------------------------------------------------

def write_per_edit_patches(editset: EditSet, source: str, out_dir: Path) -> Path:
    """Write one standalone unified diff per edit into ``out_dir/edits/``."""
    patch_dir = out_dir / "edits"
    patch_dir.mkdir(parents=True, exist_ok=True)
    for edit_id, patch in editset.per_edit_patches(source).items():
        (patch_dir / f"{edit_id}.patch").write_text(patch, encoding="utf-8")
    index = [
        {
            "id": edit.id,
            "check_id": edit.check_id,
            "tier": edit.tier.value,
            "line": edit.line,
            "patch": f"edits/{edit.id}.patch",
            "summary": edit.short(80),
        }
        for edit in editset.edits
    ]
    path = patch_dir / "index.json"
    path.write_text(json.dumps(index, indent=2), encoding="utf-8")
    return patch_dir


# ---------------------------------------------------------------------------
# Git history
# ---------------------------------------------------------------------------

def write_git_history(
    editset: EditSet,
    source: str,
    out_dir: Path,
    *,
    paper_id: str,
) -> Path | None:
    """Build a git repository with one commit per edit.

    This is the cheapest possible "trackable and individually reversible":
    thirty lines of code and the editor gets tooling they already know instead
    of a bespoke review UI.  Returns the repository path, or ``None`` when git
    is unavailable.
    """
    if not shutil.which("git"):
        return None

    repo = out_dir / "history"
    repo.mkdir(parents=True, exist_ok=True)
    target = repo / editset.file

    def _git(*args: str) -> bool:
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={
                "GIT_AUTHOR_NAME": "aiagent prescreen",
                "GIT_AUTHOR_EMAIL": "aiagent@localhost",
                "GIT_COMMITTER_NAME": "aiagent prescreen",
                "GIT_COMMITTER_EMAIL": "aiagent@localhost",
                "HOME": str(repo),
                "PATH": "/usr/bin:/bin:/usr/local/bin",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_SYSTEM": "/dev/null",
            },
        )
        return result.returncode == 0

    if not (repo / ".git").exists() and not _git("init", "--quiet", "-b", "main"):
        return None

    target.write_text(source, encoding="utf-8")
    _git("add", "--", editset.file)
    _git("commit", "--quiet", "--allow-empty", "-m",
         f"{paper_id}: author submission as received")

    # Apply edits one at a time, in source order, committing each.
    applied: list[str] = []
    for edit in editset.edits:
        applied.append(edit.id)
        try:
            target.write_text(editset.apply(source, applied), encoding="utf-8")
        except Exception:  # noqa: BLE001 — never let history-building break a run
            log.debug("ignored", exc_info=True)
            applied.pop()
            continue
        _git("add", "--", editset.file)
        _git(
            "commit", "--quiet", "--allow-empty", "-m",
            f"[{edit.tier.value}] {edit.check_id} ({edit.id}) line {edit.line}\n\n"
            f"{edit.message}\n\n"
            f"before: {edit.before!r}\nafter:  {edit.after!r}\n"
            f"rule:   {edit.rule or '(none recorded)'}\n"
            f"source: {edit.evidence.source}"
            + ("" if edit.evidence.checked else " (NOT VERIFIED)"),
        )

    (repo / "README.txt").write_text(
        f"""One commit per proposed edit, oldest first.

    git log --oneline          list every edit
    git log -p                 read each edit as a diff
    git show <sha>             one edit, with its reason in the message
    git revert <sha>           undo one edit, keeping the rest

The first commit is the submission exactly as the author sent it, so
`git diff main~{len(applied)} -- {editset.file}` is the complete change set.
""",
        encoding="utf-8",
    )
    return repo


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
