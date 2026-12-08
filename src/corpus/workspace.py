"""The study workspace beside a pulled conference: where the tool's work on it goes.

A conference downloaded from Indico (``aiagent download``) is evidence: what
each author sent (``<CODE>/original``) and what the editors made of it
(``<CODE>/current``), with the editors' tags in ``<CODE>/manifest.json``.
Nothing the tool does may change it, so its work goes in a workspace beside
it, ``<conference>.study``::

    NAPAC2025/                    the download, never written
    NAPAC2025.study/
        study.json                which conference this workspace belongs to
        index.json                copied from the conference
        <CODE>/manifest.json      copied
        <CODE>/original/          the author's files, cloned; the tool writes
                                  aiagent_prescreen/ and Editing_Files/ here
        <CODE>/current/           the editors' files, cloned
        _diffs/, study_score.json measurements

The workspace has the conference's own layout, so everything that reads a
pulled conference reads it unchanged: the desk, :func:`src.corpus.index.load`,
the title and author check (through each manifest).

Files are *cloned* where the disk can: copy-on-write, so instant and taking no
space (APFS on macOS, reflinks on Linux); a plain copy elsewhere. Either way the
workspace's files are its own — editing one never reaches the conference.

Earlier versions wrote into the conference itself (``aiagent_prescreen/`` under
each ``original/``, ``_diffs/``, ``.aiagent_desk.json``). :func:`ensure` moves
that work into the workspace, where it is found again, decisions included.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

SUFFIX = ".study"
MARKER = "study.json"
INDEX = "index.json"
MANIFEST = "manifest.json"
REVISIONS = ("original", "current")
#: What the tool writes inside a revision folder.
TOOL_OUTPUT = ("aiagent_prescreen", "Editing_Files")
#: What earlier versions wrote at the top of the conference.
CONFERENCE_OUTPUT = ("_diffs", ".aiagent_desk.json")


class NotAConference(ValueError):
    """The folder is not a conference downloaded from Indico."""


def workspace_for(conference: Path) -> Path:
    conference = Path(conference).expanduser().resolve()
    return conference.parent / (conference.name + SUFFIX)


def is_workspace(path: Path) -> bool:
    return (Path(path) / MARKER).is_file()


def conference_of(workspace: Path) -> Path | None:
    """The conference a workspace belongs to, or None."""
    try:
        data = json.loads((Path(workspace) / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get("conference") if isinstance(data, dict) else None
    return Path(value) if value else None


def is_conference(path: Path) -> bool:
    path = Path(path)
    return (path / INDEX).is_file() and not is_workspace(path)


# ---------------------------------------------------------------------------
# Cloning a file
# ---------------------------------------------------------------------------

def _clonefile_macos(source: Path, target: Path) -> bool:
    import ctypes

    try:
        libc = ctypes.CDLL(None, use_errno=True)
        clonefile = libc.clonefile
    except (OSError, AttributeError):
        return False
    clonefile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    return clonefile(os.fsencode(source), os.fsencode(target), 0) == 0


def _reflink_linux(source: Path, target: Path) -> bool:
    if sys.platform == "win32":
        return False                  # no fcntl on Windows (and pyright checks it there)
    import fcntl

    ficlone = 0x40049409
    try:
        with open(source, "rb") as src, open(target, "wb") as dst:
            fcntl.ioctl(dst.fileno(), ficlone, src.fileno())
    except OSError:
        try:
            target.unlink()
        except OSError:
            pass
        return False
    shutil.copystat(source, target)
    return True


def clone_file(source: Path, target: Path) -> str:
    """Copy *source* to *target* (which must not exist): ``"clone"`` or ``"copy"``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin" and _clonefile_macos(source, target):
        return "clone"
    if sys.platform.startswith("linux") and _reflink_linux(source, target):
        return "clone"
    shutil.copy2(source, target)
    return "copy"


def _stale(source: Path, target: Path) -> bool:
    """Should *target* be (re)made from *source*: missing, or the download's is newer?

    Only newer: a file changed in the workspace by hand is never put back.
    """
    try:
        made = target.stat().st_mtime
    except OSError:
        return True
    return source.stat().st_mtime > made + 1


def _mirror(source: Path, target: Path, report: "Prepared") -> None:
    """*target* gets every file of *source* it lacks, or has an older copy of.

    The tool's own output inside *source* (left by an earlier version) is not
    copied: :func:`ensure` moves it.
    """
    for directory, subdirs, files in os.walk(source):
        here = Path(directory)
        rel = here.relative_to(source)
        if rel == Path("."):
            subdirs[:] = [d for d in subdirs if d not in TOOL_OUTPUT]
        for name in files:
            src = here / name
            dst = target / rel / name
            if not _stale(src, dst):
                continue
            dst.unlink(missing_ok=True)      # the download has a newer one
            report.files += 1
            report.how.add(clone_file(src, dst))


# ---------------------------------------------------------------------------
# The workspace
# ---------------------------------------------------------------------------

@dataclass
class Prepared:
    """What :func:`ensure` did."""

    conference: Path
    workspace: Path
    papers: int = 0
    files: int = 0                           # cloned or copied this time
    how: set = field(default_factory=set)    # {"clone"}, {"copy"} or both
    moved: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)   # in both places: left where it was

    def summary(self) -> str:
        parts = [f"{self.papers} papers"]
        if self.files:
            kind = "cloned" if self.how == {"clone"} else "copied"
            parts.append(f"{self.files} files {kind} from the download")
        if self.moved:
            parts.append(f"{len(self.moved)} earlier results moved out of the download")
        return ", ".join(parts)


def ensure(conference: Path, *, progress: Callable[[int, int, str], None] | None = None
           ) -> Prepared:
    """Make (or bring up to date) the workspace of *conference*; never write to it,
    except to move the tool's own earlier output out of it.

    *progress(done, total, paper)* is called per paper.
    """
    conference = Path(conference).expanduser().resolve()
    if is_workspace(conference):
        raise NotAConference(f"{conference} is a study workspace; open the conference it "
                             f"belongs to ({conference_of(conference)}), or this one directly "
                             "with aiagent study.")
    if not (conference / INDEX).is_file():
        raise NotAConference(f"{conference} is not a conference downloaded from Indico (it has "
                             "no index.json). Download one with: aiagent download FOLDER "
                             "--event N")
    workspace = workspace_for(conference)
    workspace.mkdir(exist_ok=True)
    report = Prepared(conference=conference, workspace=workspace)

    marker = workspace / MARKER
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        created = json.loads(marker.read_text(encoding="utf-8")).get("created", now)
    except (OSError, ValueError, AttributeError):
        created = now
    marker.write_text(json.dumps({"conference": str(conference), "created": created,
                                  "updated": now}, indent=1), encoding="utf-8")

    if _stale(conference / INDEX, workspace / INDEX):
        (workspace / INDEX).unlink(missing_ok=True)
        clone_file(conference / INDEX, workspace / INDEX)

    for name in CONFERENCE_OUTPUT:
        _move_out(conference / name, workspace / name, name, report)

    papers = sorted(p for p in conference.iterdir()
                    if p.is_dir() and (any((p / r).is_dir() for r in REVISIONS)
                                       or (p / MANIFEST).is_file()))
    for done, paper in enumerate(papers, start=1):
        target = workspace / paper.name
        target.mkdir(exist_ok=True)
        if (paper / MANIFEST).is_file() and _stale(paper / MANIFEST, target / MANIFEST):
            (target / MANIFEST).unlink(missing_ok=True)
            clone_file(paper / MANIFEST, target / MANIFEST)
        for revision in REVISIONS:
            source = paper / revision
            if not source.is_dir():
                continue
            for output in TOOL_OUTPUT:
                _move_out(source / output, target / revision / output,
                          f"{paper.name}/{revision}/{output}", report)
            _mirror(source, target / revision, report)
        report.papers += 1
        if progress:
            progress(done, len(papers), paper.name)
    return report


def _move_out(source: Path, target: Path, label: str, report: Prepared) -> None:
    """Move the tool's earlier output from the conference into the workspace."""
    if not source.exists() and not source.is_symlink():
        return
    if target.exists():
        report.left.append(label)            # the workspace's own copy wins
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(source, target)           # same disk: a rename, nothing copied
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(str(source), str(target))
    report.moved.append(label)


def resolve(path: Path) -> tuple[Path, Path]:
    """``(conference, workspace)`` for a conference or a workspace path."""
    path = Path(path).expanduser().resolve()
    if is_workspace(path):
        conference = conference_of(path)
        if conference is None:
            raise NotAConference(f"{path / MARKER} does not say which conference it is for.")
        return conference, path
    return path, workspace_for(path)


__all__ = ["CONFERENCE_OUTPUT", "MARKER", "NotAConference", "Prepared", "SUFFIX",
           "TOOL_OUTPUT", "clone_file", "conference_of", "ensure", "is_conference",
           "is_workspace", "resolve", "workspace_for"]
